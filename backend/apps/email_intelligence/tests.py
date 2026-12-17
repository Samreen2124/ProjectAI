import json
from datetime import datetime, timedelta, timezone as datetime_timezone
from queue import Queue
from threading import Event, Thread
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from django.urls import reverse
from google.genai import errors as genai_errors
import httpx
from langchain_core.messages import AIMessage
from rest_framework.status import (
    HTTP_201_CREATED,
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_404_NOT_FOUND,
    HTTP_200_OK,
    HTTP_409_CONFLICT,
    HTTP_403_FORBIDDEN,
    HTTP_502_BAD_GATEWAY,
)
from rest_framework.test import APITestCase

from .models import (
    PROCESSING_STALE_TIMEOUT,
    EmailAction,
    EmailRecord,
)
from agents.email_agent.workflow import (
    EXTRACTION_FIELDS,
    EMAIL_AGENT_TYPE,
    EMAIL_GEMINI_FALLBACK_MODEL,
    EMAIL_GEMINI_PRIMARY_MODEL,
    POLICY_UNAVAILABLE_NOTICE,
    EmailAlreadyProcessing,
    EmailAgentResponseError,
    EmailProcessingError,
    _invoke_email_model,
    _parse_json_object,
    _retrieve_policy_context,
    _response_text,
    classify_email,
    extract_information,
    get_email_chat_model,
    generate_response_draft,
    process_email_record,
)


User = get_user_model()
RECEIVED_AT = datetime(2026, 12, 9, 10, 0, tzinfo=datetime_timezone.utc)


class EmailRecordModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='employee@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )

    def test_record_validation_rejects_invalid_email_and_blank_content(self):
        email = EmailRecord(
            submitted_by=self.user,
            sender_email='not-an-email',
            subject='  ',
            body='  ',
            received_at=RECEIVED_AT,
        )

        with self.assertRaises(ValidationError) as raised:
            email.full_clean()

        self.assertIn('sender_email', raised.exception.message_dict)
        self.assertIn('subject', raised.exception.message_dict)
        self.assertIn('body', raised.exception.message_dict)


class EmailRecordAPITests(APITestCase):
    def setUp(self):
        self.employee = User.objects.create_user(
            email='employee@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )
        self.other_employee = User.objects.create_user(
            email='other@example.com',
            full_name='Jordan Example',
            password='S3cure-lantern!47-shade',
        )
        self.admin = User.objects.create_user(
            email='admin@example.com',
            full_name='Alex Admin',
            password='S3cure-lantern!47-shade',
            role=User.Role.ADMIN,
        )
        self.list_url = reverse('email_agent:email-list')

    def email_data(self, **overrides):
        data = {
            'sender_email': 'customer@example.com',
            'subject': 'Order delivery question',
            'body': 'Could you tell me when my order will arrive?',
            'received_at': '2026-12-09T10:00:00Z',
        }
        data.update(overrides)
        return data

    def create_record(self, submitted_by, **overrides):
        data = {
            'sender_email': 'customer@example.com',
            'subject': 'Order delivery question',
            'body': 'Could you tell me when my order will arrive?',
            'received_at': RECEIVED_AT,
        }
        data.update(overrides)
        return EmailRecord.objects.create(
            submitted_by=submitted_by,
            **data,
        )

    def test_submission_requires_authentication(self):
        response = self.client.post(self.list_url, self.email_data(), format='json')

        self.assertEqual(response.status_code, HTTP_401_UNAUTHORIZED)

    def test_employee_can_submit_email_and_server_sets_defaults(self):
        self.client.force_authenticate(user=self.employee)

        response = self.client.post(
            self.list_url,
            self.email_data(
                retrieved_policy_context=[{'text': 'Client-supplied policy.'}]
            ),
            format='json',
        )

        self.assertEqual(response.status_code, HTTP_201_CREATED)
        record = EmailRecord.objects.get()
        self.assertEqual(record.submitted_by, self.employee)
        self.assertEqual(record.category, EmailRecord.Category.GENERAL)
        self.assertEqual(record.status, EmailRecord.ProcessingStatus.PENDING)
        self.assertEqual(record.retrieved_policy_context, [])
        self.assertEqual(response.data['retrieved_policy_context'], [])
        self.assertNotIn('submitted_by', response.data)
        self.assertEqual(response.data['extracted_information'], {})
        self.assertEqual(response.data['response_draft'], '')

    def test_submission_validates_required_and_invalid_fields(self):
        self.client.force_authenticate(user=self.employee)

        missing_fields = self.client.post(
            self.list_url,
            {'sender_email': 'customer@example.com'},
            format='json',
        )
        invalid_fields = self.client.post(
            self.list_url,
            self.email_data(
                sender_email='invalid-address',
                subject='  ',
                body='  ',
            ),
            format='json',
        )

        self.assertEqual(missing_fields.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('subject', missing_fields.data)
        self.assertIn('body', missing_fields.data)
        self.assertEqual(invalid_fields.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('sender_email', invalid_fields.data)
        self.assertIn('subject', invalid_fields.data)
        self.assertIn('body', invalid_fields.data)

    def test_list_only_returns_submitting_employees_records(self):
        own_record = self.create_record(self.employee)
        self.create_record(self.other_employee, subject='Other email')
        self.client.force_authenticate(user=self.employee)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, HTTP_200_OK)
        self.assertEqual([item['id'] for item in response.data], [own_record.pk])
        self.assertNotIn('body', response.data[0])

    def test_employee_cannot_view_another_users_email(self):
        other_record = self.create_record(self.other_employee)
        self.client.force_authenticate(user=self.employee)

        response = self.client.get(
            reverse('email_agent:email-detail', args=(other_record.pk,))
        )

        self.assertEqual(response.status_code, HTTP_404_NOT_FOUND)

    def test_admin_can_list_and_view_all_email_records(self):
        record = self.create_record(self.employee)
        self.create_record(self.other_employee, subject='Other email')
        self.client.force_authenticate(user=self.admin)

        list_response = self.client.get(self.list_url)
        detail_response = self.client.get(
            reverse('email_agent:email-detail', args=(record.pk,))
        )

        self.assertEqual(list_response.status_code, HTTP_200_OK)
        self.assertEqual(len(list_response.data), 2)
        self.assertEqual(detail_response.status_code, HTTP_200_OK)
        self.assertEqual(detail_response.data['body'], record.body)

    def test_detail_includes_email_action_history(self):
        record = self.create_record(self.employee)
        action = EmailAction.objects.create(
            email=record,
            action_type=EmailAction.ActionType.APPROVED,
            performed_by=self.employee,
            comments='Reviewed and approved.',
        )
        self.client.force_authenticate(user=self.employee)

        response = self.client.get(
            reverse('email_agent:email-detail', args=(record.pk,))
        )

        self.assertEqual(response.status_code, HTTP_200_OK)
        self.assertEqual(len(response.data['actions']), 1)
        self.assertEqual(response.data['actions'][0]['id'], action.pk)
        self.assertEqual(response.data['actions'][0]['action_type'], 'APPROVED')
        self.assertEqual(
            response.data['actions'][0]['performed_by_name'],
            self.employee.full_name,
        )

    def test_detail_marks_stale_processing_record_as_retryable(self):
        record = self.create_record(self.employee)
        stale_time = timezone.now() - PROCESSING_STALE_TIMEOUT - timedelta(seconds=1)
        EmailRecord.objects.filter(pk=record.pk).update(
            status=EmailRecord.ProcessingStatus.PROCESSING,
            updated_at=stale_time,
        )
        self.client.force_authenticate(user=self.employee)

        response = self.client.get(
            reverse('email_agent:email-detail', args=(record.pk,))
        )

        self.assertEqual(response.status_code, HTTP_200_OK)
        self.assertTrue(response.data['processing_stale'])

    def classification_payload(self, category='COMPLAINT'):
        return {
            'category': category,
            'short_summary': 'Customer reports a delivery issue.',
            'confidence_score': 0.94,
            'reasoning': 'The message explicitly describes a delivery issue.',
        }

    def extraction_payload(self):
        return {field: None for field in EXTRACTION_FIELDS}

    def mocked_chat_model(self, category='COMPLAINT'):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload(category))
            ),
            SimpleNamespace(content=json.dumps(self.extraction_payload())),
            SimpleNamespace(content='Thank you for contacting us. We will review your message.'),
        ]
        return model

    def process_url(self, record):
        return reverse('email_agent:email-process', args=(record.pk,))

    def test_owner_can_trigger_email_processing(self):
        record = self.create_record(self.employee)
        model = self.mocked_chat_model()
        policy_retriever = Mock(return_value=[{
            'text': 'Delivery questions are reviewed by the support team.',
            'metadata': {'source': 'faq/delivery', 'document_name': 'Delivery FAQ'},
            'distance': 0.2,
        }])
        self.client.force_authenticate(user=self.employee)

        with (
            patch('agents.email_agent.workflow.get_email_chat_model', return_value=model),
            patch(
                'agents.email_agent.workflow.retrieve_context',
                side_effect=policy_retriever,
            ),
        ):
            response = self.client.post(self.process_url(record))

        self.assertEqual(response.status_code, HTTP_200_OK)
        record.refresh_from_db()
        self.assertEqual(record.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertEqual(record.category, EmailRecord.Category.COMPLAINT)
        self.assertEqual(
            record.classification_details['short_summary'],
            'Customer reports a delivery issue.',
        )
        self.assertEqual(
            record.retrieved_policy_context[0]['text'],
            'Delivery questions are reviewed by the support team.',
        )
        self.assertEqual(
            response.data['retrieved_policy_context'][0]['metadata']['source'],
            'faq/delivery',
        )
        self.assertIn('Delivery FAQ', model.invoke.call_args.args[0])
        policy_retriever.assert_called_once()
        self.assertIn('COMPLAINT', policy_retriever.call_args.args[0])
        self.assertEqual(
            record.actions.get().action_type,
            EmailAction.ActionType.DRAFT_CREATED,
        )

    def test_process_endpoint_rejects_a_live_processing_attempt(self):
        record = self.create_record(self.employee)
        token = uuid4()
        EmailRecord.objects.filter(pk=record.pk).update(
            status=EmailRecord.ProcessingStatus.PROCESSING,
            processing_token=token,
            processing_heartbeat_at=timezone.now(),
        )
        self.client.force_authenticate(user=self.employee)

        response = self.client.post(self.process_url(record), {}, format='json')

        self.assertEqual(response.status_code, HTTP_409_CONFLICT)
        self.assertIn('already being processed', response.data['detail'])
        record.refresh_from_db()
        self.assertEqual(record.status, EmailRecord.ProcessingStatus.PROCESSING)
        self.assertEqual(record.processing_token, token)

    def test_employee_cannot_process_another_users_email(self):
        record = self.create_record(self.other_employee)
        self.client.force_authenticate(user=self.employee)

        with patch('apps.email_intelligence.views.process_email_record') as process:
            response = self.client.post(self.process_url(record))

        self.assertEqual(response.status_code, HTTP_404_NOT_FOUND)
        process.assert_not_called()
        record.refresh_from_db()
        self.assertEqual(record.status, EmailRecord.ProcessingStatus.PENDING)

    def test_admin_can_process_another_users_email(self):
        record = self.create_record(self.other_employee)
        model = self.mocked_chat_model(category='DELIVERY')
        self.client.force_authenticate(user=self.admin)

        with (
            patch('agents.email_agent.workflow.get_email_chat_model', return_value=model),
            patch(
                'agents.email_agent.workflow.retrieve_context',
                return_value=[],
            ),
        ):
            response = self.client.post(self.process_url(record))

        self.assertEqual(response.status_code, HTTP_200_OK)
        record.refresh_from_db()
        self.assertEqual(record.category, EmailRecord.Category.DELIVERY)
        self.assertEqual(record.actions.get().performed_by, self.admin)
        self.assertIn(POLICY_UNAVAILABLE_NOTICE, record.response_draft)


class DocumentUploadAPITests(APITestCase):
    def setUp(self):
        self.employee = User.objects.create_user(
            email='employee@example.com',
            full_name='Taylor Example',
            password='S3cure-lantern!47-shade',
        )
        self.admin = User.objects.create_user(
            email='admin@example.com',
            full_name='Alex Admin',
            password='S3cure-lantern!47-shade',
            role=User.Role.ADMIN,
        )
        self.url = reverse('email_agent:document-upload')

    def upload(self, name='policy.txt', content=b'Company policy text.'):
        return self.client.post(
            self.url,
            {'file': SimpleUploadedFile(name, content, content_type='text/plain')},
            format='multipart',
        )

    def test_admin_can_upload_and_index_document_chunks(self):
        self.client.force_authenticate(user=self.admin)
        store = Mock()
        store.add_documents.return_value = 1

        with patch(
            'apps.email_intelligence.views.ChromaVectorStore',
            return_value=store,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, HTTP_201_CREATED)
        self.assertEqual(
            response.data,
            {'document_name': 'policy.txt', 'indexed_chunks': 1},
        )
        chunks = store.add_documents.call_args.args[0]
        self.assertEqual(chunks[0].text, 'Company policy text.')
        self.assertEqual(chunks[0].metadata['source'], 'company_documents/policy.txt')
        self.assertEqual(chunks[0].metadata['document_name'], 'policy.txt')
        self.assertEqual(chunks[0].metadata['agent_type'], 'email')
        store.add_documents.assert_called_once_with(chunks, agent_type='email')

    def test_upload_requires_authentication_and_admin_role(self):
        self.assertEqual(self.upload().status_code, HTTP_401_UNAUTHORIZED)

        self.client.force_authenticate(user=self.employee)
        with patch('apps.email_intelligence.views.process_uploaded_document') as process:
            response = self.upload()

        self.assertEqual(response.status_code, HTTP_403_FORBIDDEN)
        process.assert_not_called()

    def test_upload_rejects_unsupported_file_type(self):
        self.client.force_authenticate(user=self.admin)

        response = self.upload(name='policy.docx')

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('Only plain text and PDF', response.data['detail'])

    def test_upload_rejects_empty_document_without_indexing(self):
        self.client.force_authenticate(user=self.admin)
        with patch('apps.email_intelligence.views.ChromaVectorStore') as store:
            response = self.upload(content=b'   \n')

        self.assertEqual(response.status_code, HTTP_400_BAD_REQUEST)
        self.assertIn('no extractable text', response.data['detail'])
        store.assert_not_called()

    def test_upload_returns_safe_error_when_storage_fails(self):
        self.client.force_authenticate(user=self.admin)
        store = Mock()
        store.add_documents.side_effect = RuntimeError(
            'private document contents and provider API key'
        )

        with (
            patch(
                'apps.email_intelligence.views.ChromaVectorStore',
                return_value=store,
            ),
            self.assertLogs('apps.email_intelligence.views', level='ERROR') as logs,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Document indexing failed. Please try again later.',
        )
        self.assertNotIn('private document contents', str(response.data))
        self.assertNotIn('API key', str(response.data))
        self.assertNotIn('private document contents', logs.output[0])
        self.assertNotIn('API key', logs.output[0])


class EmailWorkflowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='workflow@example.com',
            full_name='Workflow User',
            password='S3cure-lantern!47-shade',
        )
        self.email = EmailRecord.objects.create(
            submitted_by=self.user,
            sender_email='jamie@example.com',
            subject='Order OR-123 arrived damaged',
            body='Hello, I am Jamie Rivera. My order OR-123 arrived damaged.',
            received_at=RECEIVED_AT,
        )
        self.email_state = {
            'sender_email': 'jamie@example.com',
            'subject': 'Order OR-123 arrived damaged',
            'body': 'Hello, I am Jamie Rivera. My order OR-123 arrived damaged.',
        }

    def classification_payload(self, category='COMPLAINT'):
        return {
            'category': category,
            'short_summary': 'Customer reports a damaged order.',
            'confidence_score': 0.91,
            'reasoning': 'The customer says the order arrived damaged.',
        }

    def extraction_payload(self):
        return {field: None for field in EXTRACTION_FIELDS}

    @override_settings(
        GEMINI_API_KEY='email-test-key',
        GEMINI_MODEL='email-test-model',
    )
    def test_email_chat_model_uses_email_specific_timeout_and_retries(self):
        with patch(
            'agents.email_agent.workflow.ChatGoogleGenerativeAI'
        ) as chat_model_class:
            result = get_email_chat_model()

        chat_model_class.assert_called_once_with(
            model=EMAIL_GEMINI_PRIMARY_MODEL,
            google_api_key='email-test-key',
            request_timeout=30,
            retries=1,
        )
        self.assertIs(result, chat_model_class.return_value)

    @override_settings(
        GEMINI_API_KEY='email-test-key',
        GEMINI_MODEL='email-primary-model',
    )
    def test_email_fallback_model_uses_primary_timeout_and_single_attempt(self):
        with patch(
            'agents.email_agent.workflow.ChatGoogleGenerativeAI'
        ) as chat_model_class:
            result = get_email_chat_model(model_name=EMAIL_GEMINI_FALLBACK_MODEL)

        chat_model_class.assert_called_once_with(
            model=EMAIL_GEMINI_FALLBACK_MODEL,
            google_api_key='email-test-key',
            request_timeout=30,
            retries=1,
        )
        self.assertIs(result, chat_model_class.return_value)

    def test_successful_first_attempt_does_not_retry(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content='success')
        fallback_factory = Mock()

        with (
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            patch('agents.email_agent.workflow.random.uniform') as jitter,
        ):
            response = _invoke_email_model(
                model,
                'prompt',
                stage='classification',
                fallback_chat_model_factory=fallback_factory,
            )

        self.assertEqual(response.content, 'success')
        self.assertEqual(model.invoke.call_count, 1)
        fallback_factory.assert_not_called()
        sleep.assert_not_called()
        jitter.assert_not_called()

    def assert_primary_retries_then_fallback(self, primary_error):
        private_prompt = 'customer@example.com Private subject Confidential body'
        primary_model = Mock()
        primary_model.invoke.side_effect = [primary_error, primary_error]
        fallback_model = Mock()
        fallback_model.invoke.return_value = SimpleNamespace(
            content='fallback result'
        )
        fallback_factory = Mock(return_value=fallback_model)
        stage_tracker = {
            'stage': 'classification',
            'model': EMAIL_GEMINI_PRIMARY_MODEL,
        }

        with (
            patch('agents.email_agent.workflow.random.uniform', return_value=0),
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            self.assertLogs(
                'agents.email_agent.workflow',
                level='WARNING',
            ) as logs,
        ):
            result = _invoke_email_model(
                primary_model,
                private_prompt,
                stage='classification',
                fallback_chat_model_factory=fallback_factory,
                stage_tracker=stage_tracker,
            )

        self.assertEqual(result.content, 'fallback result')
        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_factory.assert_called_once_with()
        fallback_model.invoke.assert_called_once_with(private_prompt)
        self.assertEqual(stage_tracker['model'], EMAIL_GEMINI_FALLBACK_MODEL)
        self.assertEqual(sleep.call_count, 1)
        log_output = '\n'.join(logs.output)
        self.assertIn('stage=classification', log_output)
        self.assertIn(f'model={EMAIL_GEMINI_FALLBACK_MODEL}', log_output)
        self.assertNotIn('customer@example.com', log_output)
        self.assertNotIn('Private subject', log_output)
        self.assertNotIn('Confidential body', log_output)

    def test_transient_503_retries_once_and_succeeds(self):
        model = Mock()
        model.invoke.side_effect = [
            genai_errors.ServerError(
                503,
                {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
            ),
            SimpleNamespace(content='success'),
        ]

        with (
            patch('agents.email_agent.workflow.random.uniform', return_value=0.1),
            patch('agents.email_agent.workflow.time.sleep') as sleep,
        ):
            response = _invoke_email_model(
                model,
                'prompt',
                stage='classification',
            )

        self.assertEqual(response.content, 'success')
        self.assertEqual(model.invoke.call_count, 2)
        sleep.assert_called_once()
        self.assertLessEqual(sleep.call_args.args[0], 0.5)

    def test_transient_504_retries_once_and_succeeds(self):
        private_prompt = (
            'customer@example.com Private subject Confidential body text'
        )
        model = Mock()
        model.invoke.side_effect = [
            genai_errors.ServerError(
                504,
                {'error': {'status': 'DEADLINE_EXCEEDED', 'message': 'timeout'}},
            ),
            SimpleNamespace(content='success'),
        ]

        with (
            patch('agents.email_agent.workflow.random.uniform', return_value=0.1),
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            self.assertLogs(
                'agents.email_agent.workflow',
                level='WARNING',
            ) as logs,
        ):
            response = _invoke_email_model(
                model,
                private_prompt,
                stage='classification',
            )

        self.assertEqual(response.content, 'success')
        self.assertEqual(model.invoke.call_count, 2)
        sleep.assert_called_once()
        self.assertIn('stage=classification', logs.output[0])
        self.assertIn('status_code=504', logs.output[0])
        self.assertNotIn('customer@example.com', logs.output[0])
        self.assertNotIn('Private subject', logs.output[0])
        self.assertNotIn('Confidential body text', logs.output[0])

    def test_primary_503_twice_falls_back_once(self):
        self.assert_primary_retries_then_fallback(
            genai_errors.ServerError(
                503,
                {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
            )
        )

    def test_primary_504_twice_falls_back_once(self):
        self.assert_primary_retries_then_fallback(
            genai_errors.ServerError(
                504,
                {'error': {'status': 'DEADLINE_EXCEEDED', 'message': 'temporary'}},
            )
        )

    def test_primary_timeout_twice_falls_back_once(self):
        self.assert_primary_retries_then_fallback(
            httpx.ReadTimeout('temporary timeout')
        )

    def test_http_timeout_retries_once_and_succeeds(self):
        model = Mock()
        model.invoke.side_effect = [
            httpx.ReadTimeout('provider timeout'),
            SimpleNamespace(content='success'),
        ]

        with (
            patch('agents.email_agent.workflow.random.uniform', return_value=0),
            patch('agents.email_agent.workflow.time.sleep') as sleep,
        ):
            response = _invoke_email_model(
                model,
                'prompt',
                stage='classification',
            )

        self.assertEqual(response.content, 'success')
        self.assertEqual(model.invoke.call_count, 2)
        sleep.assert_called_once()

    def test_transient_failure_twice_stops_at_maximum_attempts(self):
        model = Mock()
        transient_error = genai_errors.ServerError(
            503,
            {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
        )
        model.invoke.side_effect = transient_error

        with (
            patch('agents.email_agent.workflow.random.uniform', return_value=0.1),
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            self.assertRaises(genai_errors.ServerError),
        ):
            _invoke_email_model(model, 'prompt', stage='classification')

        self.assertEqual(model.invoke.call_count, 2)
        sleep.assert_called_once()

    def test_authentication_error_is_not_retried(self):
        model = Mock()
        model.invoke.side_effect = genai_errors.ClientError(
            401,
            {'error': {'status': 'UNAUTHENTICATED', 'message': 'invalid key'}},
        )
        fallback_factory = Mock()

        with (
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            self.assertRaises(genai_errors.ClientError),
        ):
            _invoke_email_model(
                model,
                'prompt',
                stage='classification',
                fallback_chat_model_factory=fallback_factory,
            )

        self.assertEqual(model.invoke.call_count, 1)
        fallback_factory.assert_not_called()
        sleep.assert_not_called()

    def test_quota_error_is_not_retried(self):
        model = Mock()
        model.invoke.side_effect = genai_errors.ClientError(
            429,
            {'error': {'status': 'RESOURCE_EXHAUSTED', 'message': 'quota'}},
        )
        fallback_factory = Mock()

        with (
            patch('agents.email_agent.workflow.time.sleep') as sleep,
            self.assertRaises(genai_errors.ClientError),
        ):
            _invoke_email_model(
                model,
                'prompt',
                stage='classification',
                fallback_chat_model_factory=fallback_factory,
            )

        self.assertEqual(model.invoke.call_count, 1)
        fallback_factory.assert_not_called()
        sleep.assert_not_called()

    def test_permission_and_model_not_found_errors_do_not_fallback(self):
        for status_code, status_text in (
            (403, 'PERMISSION_DENIED'),
            (404, 'NOT_FOUND'),
        ):
            with self.subTest(status_code=status_code):
                model = Mock()
                model.invoke.side_effect = genai_errors.ClientError(
                    status_code,
                    {'error': {'status': status_text, 'message': 'unavailable'}},
                )
                fallback_factory = Mock()

                with self.assertRaises(genai_errors.ClientError):
                    _invoke_email_model(
                        model,
                        'prompt',
                        stage='classification',
                        fallback_chat_model_factory=fallback_factory,
                    )

                self.assertEqual(model.invoke.call_count, 1)
                fallback_factory.assert_not_called()

    def test_invalid_json_output_is_not_retried(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content='not valid JSON')
        fallback_factory = Mock()

        response = _invoke_email_model(
            model,
            'prompt',
            stage='classification',
            fallback_chat_model_factory=fallback_factory,
        )

        with self.assertRaises(EmailAgentResponseError):
            _parse_json_object(response, stage='classify_email')

        self.assertEqual(model.invoke.call_count, 1)
        fallback_factory.assert_not_called()

    def test_response_text_accepts_string_content(self):
        response = SimpleNamespace(content='  A plain response.  ')

        self.assertEqual(
            _response_text(response, stage='generate_response_draft'),
            'A plain response.',
        )

    def test_response_text_accepts_langchain_text_blocks(self):
        response = SimpleNamespace(content=[
            {'type': 'text', 'text': '{"category":'},
            {'type': 'text', 'text': '"GENERAL"}'},
        ])

        self.assertEqual(
            _response_text(response, stage='classify_email'),
            '{"category":"GENERAL"}',
        )

    def test_response_text_rejects_empty_content_and_logs_safe_diagnostics(self):
        response = SimpleNamespace(
            content='  ',
            response_metadata={'finish_reason': 'MAX_TOKENS'},
        )

        with self.assertLogs('agents.email_agent.workflow', level='WARNING') as logs:
            with self.assertRaisesRegex(
                EmailAgentResponseError,
                'empty response',
            ):
                _response_text(response, stage='classify_email')

        diagnostic = logs.output[0]
        self.assertIn('stage=classify_email', diagnostic)
        self.assertIn('response_type=SimpleNamespace', diagnostic)
        self.assertIn('content_type=str', diagnostic)
        self.assertIn('finish_reason=MAX_TOKENS', diagnostic)
        self.assertNotIn(self.email_state['body'], diagnostic)

    def test_response_text_rejects_empty_text_block_lists(self):
        for content in ([], [{'type': 'text', 'text': '  '}]):
            with self.subTest(content=content):
                with self.assertRaisesRegex(
                    EmailAgentResponseError,
                    'empty response',
                ):
                    _response_text(
                        SimpleNamespace(content=content),
                        stage='classify_email',
                    )

    def test_response_text_rejects_invalid_content_format(self):
        response = SimpleNamespace(content={'text': 'not supported'})

        with self.assertLogs('agents.email_agent.workflow', level='WARNING') as logs:
            with self.assertRaisesRegex(
                EmailAgentResponseError,
                'invalid response format',
            ):
                _response_text(response, stage='extract_information')

        self.assertIn('stage=extract_information', logs.output[0])
        self.assertIn('content_type=dict', logs.output[0])

    def mocked_chat_model(self, category='COMPLAINT'):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload(category))
            ),
            SimpleNamespace(content=json.dumps(self.extraction_payload())),
            SimpleNamespace(content='We are sorry to hear about the issue.'),
        ]
        return model

    def assert_processing_failure_stage(self, stage, model, policy_retriever=None):
        with self.assertLogs('agents.email_agent.workflow', level='ERROR') as logs:
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=model,
                    policy_retriever=policy_retriever or Mock(return_value=[]),
                )

        log_output = '\n'.join(logs.output)
        self.assertIn(f'stage={stage}', log_output)
        self.assertIn('exception_type=', log_output)
        self.assertNotIn(self.email.sender_email, log_output)
        self.assertNotIn(self.email.subject, log_output)
        self.assertNotIn(self.email.body, log_output)
        return log_output

    def test_classification_failure_log_includes_stage_without_email_content(self):
        model = Mock()
        model.invoke.side_effect = RuntimeError(
            f'{self.email.sender_email} {self.email.subject} {self.email.body}'
        )

        self.assert_processing_failure_stage('classification', model)

    def test_extraction_failure_log_includes_stage_without_email_content(self):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload())
            ),
            RuntimeError(
                f'{self.email.sender_email} {self.email.subject} {self.email.body}'
            ),
        ]

        self.assert_processing_failure_stage('extraction', model)

    def test_draft_generation_failure_log_includes_stage_without_email_content(self):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload())
            ),
            SimpleNamespace(content=json.dumps(self.extraction_payload())),
            RuntimeError(
                f'{self.email.sender_email} {self.email.subject} {self.email.body}'
            ),
        ]

        self.assert_processing_failure_stage('draft_generation', model)

    def test_policy_retrieval_failure_log_includes_stage_and_provider_status(self):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload())
            ),
            SimpleNamespace(content=json.dumps(self.extraction_payload())),
        ]
        retriever = Mock(
            side_effect=genai_errors.ServerError(
                504,
                {'error': {'status': 'DEADLINE_EXCEEDED', 'message': 'temporary'}},
            )
        )

        log_output = self.assert_processing_failure_stage(
            'policy_retrieval',
            model,
            policy_retriever=retriever,
        )

        self.assertIn('status_code=504', log_output)

    def test_all_chat_stages_use_the_same_fallback_policy(self):
        classification_response = SimpleNamespace(
            content=json.dumps(self.classification_payload())
        )
        extraction_response = SimpleNamespace(
            content=json.dumps(self.extraction_payload())
        )
        draft_response = SimpleNamespace(
            content='We will review your request.'
        )
        error = genai_errors.ServerError(
            503,
            {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
        )
        primary_calls = {
            'classification': [
                error,
                error,
                extraction_response,
                draft_response,
            ],
            'extraction': [
                classification_response,
                error,
                error,
                draft_response,
            ],
            'draft_generation': [
                classification_response,
                extraction_response,
                error,
                error,
            ],
        }
        fallback_responses = {
            'classification': classification_response,
            'extraction': extraction_response,
            'draft_generation': draft_response,
        }

        for stage, calls in primary_calls.items():
            with self.subTest(stage=stage):
                record = EmailRecord.objects.create(
                    submitted_by=self.user,
                    sender_email='customer@example.com',
                    subject=f'{stage} fallback test',
                    body=f'Private body for {stage}.',
                    received_at=RECEIVED_AT,
                )
                primary_model = Mock()
                primary_model.invoke.side_effect = calls
                fallback_model = Mock()
                fallback_model.invoke.return_value = fallback_responses[stage]
                fallback_factory = Mock(return_value=fallback_model)

                with (
                    patch(
                        'agents.email_agent.workflow.get_email_chat_model',
                        side_effect=lambda *, model_name: fallback_factory()
                        if model_name == EMAIL_GEMINI_FALLBACK_MODEL
                        else self.fail('Unexpected model construction.'),
                    ) as get_model,
                    patch(
                        'agents.email_agent.workflow.random.uniform',
                        return_value=0,
                    ),
                    patch('agents.email_agent.workflow.time.sleep'),
                    self.assertLogs(
                        'agents.email_agent.workflow',
                        level='INFO',
                    ) as logs,
                ):
                    result = process_email_record(
                        record.pk,
                        requested_by=self.user,
                        chat_model=primary_model,
                        policy_retriever=Mock(return_value=[]),
                    )

                self.assertEqual(result.status, EmailRecord.ProcessingStatus.COMPLETED)
                self.assertEqual(
                    primary_model.invoke.call_count,
                    len(calls),
                )
                fallback_factory.assert_called_once_with()
                fallback_model.invoke.assert_called_once()
                get_model.assert_called_once_with(
                    model_name=EMAIL_GEMINI_FALLBACK_MODEL
                )
                log_output = '\n'.join(logs.output)
                self.assertIn(f'stage={stage}', log_output)
                self.assertIn(f'model={EMAIL_GEMINI_FALLBACK_MODEL}', log_output)
                self.assertNotIn(record.sender_email, log_output)
                self.assertNotIn(record.subject, log_output)
                self.assertNotIn(record.body, log_output)

    @override_settings(DEBUG=True, GEMINI_API_KEY='fallback-test-secret')
    def test_fallback_failure_cleans_up_processing_without_sensitive_logs(self):
        primary_model = Mock()
        primary_error = genai_errors.ServerError(
            503,
            {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
        )
        primary_model.invoke.side_effect = [primary_error, primary_error]
        fallback_model = Mock()
        fallback_model.invoke.side_effect = genai_errors.ServerError(
            503,
            {
                'error': {
                    'status': 'UNAVAILABLE',
                    'message': (
                        f'{self.email.sender_email} {self.email.subject} '
                        f'{self.email.body} fallback-test-secret'
                    ),
                }
            },
        )

        with (
            patch(
                'agents.email_agent.workflow.get_email_chat_model',
                return_value=fallback_model,
            ) as get_model,
            patch('agents.email_agent.workflow.random.uniform', return_value=0),
            patch('agents.email_agent.workflow.time.sleep'),
            self.assertLogs(
                'agents.email_agent.workflow',
                level='WARNING',
            ) as logs,
        ):
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=primary_model,
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertIsNone(self.email.processing_token)
        self.assertIsNone(self.email.processing_heartbeat_at)
        self.assertEqual(self.email.actions.count(), 0)
        get_model.assert_called_once_with(model_name=EMAIL_GEMINI_FALLBACK_MODEL)
        fallback_model.invoke.assert_called_once()
        log_output = '\n'.join(logs.output)
        self.assertIn('stage=classification', log_output)
        self.assertIn(f'model={EMAIL_GEMINI_FALLBACK_MODEL}', log_output)
        self.assertIn('status_code=503', log_output)
        self.assertNotIn(self.email.sender_email, log_output)
        self.assertNotIn(self.email.subject, log_output)
        self.assertNotIn(self.email.body, log_output)
        self.assertNotIn('fallback-test-secret', log_output)

    def test_classification_accepts_each_supported_category(self):
        for category in EmailRecord.Category.values:
            model = Mock()
            model.invoke.return_value = SimpleNamespace(
                content=json.dumps(self.classification_payload(category))
            )
            with self.subTest(category=category):
                result = classify_email(self.email_state, model)
                self.assertEqual(result['category'], category)
                self.assertEqual(result['classification']['category'], category)
                self.assertEqual(result['classification']['confidence_score'], 0.91)

    def test_classification_parses_valid_json(self):
        model = Mock()
        model.invoke.return_value = AIMessage(
            content=json.dumps(self.classification_payload())
        )

        result = classify_email(self.email_state, model)

        self.assertEqual(result['category'], 'COMPLAINT')
        self.assertEqual(
            result['classification']['short_summary'],
            self.classification_payload()['short_summary'],
        )

    def test_classification_parses_json_in_markdown_fence(self):
        fenced_json = (
            '```json\n'
            f'{json.dumps(self.classification_payload())}\n'
            '```'
        )
        model = Mock()
        model.invoke.return_value = AIMessage(content=fenced_json)

        result = classify_email(self.email_state, model)

        self.assertEqual(result['category'], 'COMPLAINT')

    def test_classification_parses_json_surrounded_by_explanatory_text(self):
        response_text = (
            'Here is the requested classification:\n'
            f'{json.dumps(self.classification_payload())}\n'
            'This is based on the email content.'
        )
        model = Mock()
        model.invoke.return_value = AIMessage(content=response_text)

        result = classify_email(self.email_state, model)

        self.assertEqual(result['category'], 'COMPLAINT')

    def test_classification_combines_text_blocks_and_ignores_non_text_blocks(self):
        classification_json = json.dumps(self.classification_payload())
        model = Mock()
        model.invoke.return_value = AIMessage(content=[
            '```json\n',
            {'type': 'text', 'text': classification_json},
            {'type': 'thinking', 'thinking': 'internal reasoning'},
            '\n```',
        ])

        result = classify_email(self.email_state, model)

        self.assertEqual(result['category'], 'COMPLAINT')

    def test_classification_rejects_empty_response_with_stage_specific_error(self):
        model = Mock()
        model.invoke.return_value = AIMessage(content=[
            {'type': 'thinking', 'thinking': 'non-response content'},
        ])

        with self.assertRaisesRegex(
            EmailAgentResponseError,
            'classify_email stage.*empty response',
        ):
            classify_email(self.email_state, model)

    def test_classification_rejects_malformed_json_with_stage_specific_error(self):
        model = Mock()
        model.invoke.return_value = AIMessage(
            content='{"category":"COMPLAINT","short_summary":'
        )

        with self.assertRaisesRegex(
            EmailAgentResponseError,
            'classify_email stage.*invalid JSON',
        ):
            classify_email(self.email_state, model)

    def test_classification_rejects_unsupported_category(self):
        model = Mock()
        model.invoke.return_value = AIMessage(
            content=json.dumps(self.classification_payload(category='UNSUPPORTED'))
        )

        with self.assertRaisesRegex(
            EmailAgentResponseError,
            'classify_email stage.*unsupported email category',
        ):
            classify_email(self.email_state, model)

    def test_extraction_preserves_present_values_and_nulls_missing_fields(self):
        state = {
            'sender_email': 'jamie@example.com',
            'subject': 'Order OR-123 for Blue Mug',
            'body': (
                'Jamie Rivera paid $25.00 in transaction TX-9. '
                'Tracking TRK-88. The package arrived damaged.'
            ),
        }
        extracted = {
            'customer_name': 'Jamie Rivera',
            'customer_email': 'jamie@example.com',
            'order_id': 'OR-123',
            'transaction_id': 'TX-9',
            'payment_amount': '$25.00',
            'product_name': 'Blue Mug',
            'delivery_reference': 'TRK-88',
            'issue_description': 'The package arrived damaged.',
        }
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content=json.dumps(extracted))

        result = extract_information(state, model)['extracted_information']

        self.assertEqual(result, extracted)

        missing_model = Mock()
        missing_model.invoke.return_value = SimpleNamespace(
            content=json.dumps(self.extraction_payload())
        )
        missing_result = extract_information(
            self.email_state,
            missing_model,
        )['extracted_information']
        self.assertEqual(missing_result, self.extraction_payload())

    def test_extraction_rejects_values_not_present_in_email(self):
        payload = self.extraction_payload()
        payload['order_id'] = 'INVENTED-123'
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content=json.dumps(payload))

        with self.assertRaises(EmailAgentResponseError):
            extract_information(self.email_state, model)

    def test_policy_retrieval_uses_category_and_email_content(self):
        retrieval_results = [{
            'text': 'Damaged-order policy excerpt.',
            'metadata': {'source': 'policy/orders', 'document_name': 'Orders'},
            'distance': 0.1,
        }]
        retriever = Mock(return_value=retrieval_results)
        state = {
            **self.email_state,
            'category': 'COMPLAINT',
        }

        result = _retrieve_policy_context(state, retriever)

        self.assertEqual(result['policy_context'], retrieval_results)
        self.assertIn('COMPLAINT', retriever.call_args.args[0])
        self.assertIn(self.email_state['body'], retriever.call_args.args[0])
        self.assertEqual(
            retriever.call_args.kwargs['filters'],
            {'agent_type': EMAIL_AGENT_TYPE},
        )

    def test_draft_generation_uses_policy_and_marks_unavailable_policy(self):
        state = {
            **self.email_state,
            'category': 'COMPLAINT',
            'classification': self.classification_payload(),
            'extracted_information': self.extraction_payload(),
            'policy_context': [{
                'text': 'Report damaged items within 30 days.',
                'metadata': {
                    'source': 'policy/damaged-items',
                    'document_name': 'Damaged Items',
                    'page_number': 3,
                },
            }],
        }
        model = Mock()
        model.invoke.return_value = SimpleNamespace(
            content='Please contact us with a photo of the damaged item.'
        )

        result = generate_response_draft(state, model)

        self.assertEqual(
            result['response_draft'],
            'Please contact us with a photo of the damaged item.',
        )
        prompt = model.invoke.call_args.args[0]
        self.assertIn('Report damaged items within 30 days.', prompt)
        self.assertIn('Do not invent payment or order status', prompt)
        self.assertIn('Do not send it', prompt)

        state['policy_context'] = []
        unavailable_draft = generate_response_draft(state, model)['response_draft']
        self.assertTrue(unavailable_draft.startswith(POLICY_UNAVAILABLE_NOTICE))

    def test_invalid_ai_response_marks_record_failed_without_partial_save(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content='not valid JSON')

        with self.assertLogs('agents.email_agent.workflow', level='ERROR') as logs:
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=model,
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(model.invoke.call_count, 1)
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertEqual(self.email.category, EmailRecord.Category.GENERAL)
        self.assertEqual(self.email.classification_details, {})
        self.assertEqual(self.email.actions.count(), 0)
        self.assertNotIn(self.email.body, logs.output[0])

    @override_settings(DEBUG=True, GEMINI_API_KEY='diagnostic-secret')
    def test_model_failure_logs_safe_detail_and_exposes_it_in_debug(self):
        model = Mock()
        model.invoke.side_effect = RuntimeError(
            'Google API returned 503 UNAVAILABLE; '
            'API key: diagnostic-secret; '
            f'email body: {self.email.body}'
        )

        with self.assertLogs('agents.email_agent.workflow', level='ERROR') as logs:
            with self.assertRaises(EmailProcessingError) as raised:
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=model,
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertEqual(self.email.actions.count(), 0)
        self.assertIn('503 UNAVAILABLE', str(raised.exception))
        self.assertIn('stage=classification', logs.output[0])
        self.assertIn('exception_type=RuntimeError', logs.output[0])
        self.assertNotIn('503 UNAVAILABLE', logs.output[0])
        self.assertNotIn('diagnostic-secret', str(raised.exception))
        self.assertNotIn('diagnostic-secret', logs.output[0])
        self.assertNotIn(self.email.body, str(raised.exception))
        self.assertNotIn(self.email.body, logs.output[0])

    @override_settings(DEBUG=False)
    def test_model_failure_keeps_generic_production_message(self):
        model = Mock()
        model.invoke.side_effect = RuntimeError('private provider details')

        with self.assertRaises(EmailProcessingError) as raised:
            process_email_record(
                self.email.pk,
                requested_by=self.user,
                chat_model=model,
                policy_retriever=Mock(return_value=[]),
            )

        self.assertEqual(
            str(raised.exception),
            'Email processing failed. Please try again later.',
        )
        self.email.refresh_from_db()
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertIsNone(self.email.processing_token)
        self.assertIsNone(self.email.processing_heartbeat_at)

    def test_late_gemini_invocation_failure_cleans_up_processing_state(self):
        model = Mock()
        model.invoke.side_effect = [
            SimpleNamespace(
                content=json.dumps(self.classification_payload())
            ),
            SimpleNamespace(content=json.dumps(self.extraction_payload())),
            RuntimeError('draft request failed'),
        ]

        with self.assertLogs('agents.email_agent.workflow', level='ERROR'):
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=model,
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(model.invoke.call_count, 3)
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertIsNone(self.email.processing_token)
        self.assertIsNone(self.email.processing_heartbeat_at)

    def test_heartbeat_start_failure_cleans_up_processing_state(self):
        heartbeat = Mock()
        heartbeat.start.side_effect = RuntimeError('heartbeat startup failed')

        with (
            patch('agents.email_agent.workflow.Thread', return_value=heartbeat),
            self.assertLogs('agents.email_agent.workflow', level='ERROR'),
        ):
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=Mock(),
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.FAILED)
        self.assertIsNone(self.email.processing_token)
        self.assertIsNone(self.email.processing_heartbeat_at)
        heartbeat.join.assert_not_called()

    def test_failure_does_not_overwrite_a_newer_processing_token(self):
        newer_token = uuid4()
        model = Mock()

        def replace_token_and_fail(_prompt):
            EmailRecord.objects.filter(pk=self.email.pk).update(
                status=EmailRecord.ProcessingStatus.PROCESSING,
                processing_token=newer_token,
                processing_heartbeat_at=timezone.now(),
            )
            raise RuntimeError('old processing attempt failed')

        model.invoke.side_effect = replace_token_and_fail

        with self.assertLogs('agents.email_agent.workflow', level='ERROR'):
            with self.assertRaises(EmailProcessingError):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=model,
                    policy_retriever=Mock(return_value=[]),
                )

        self.email.refresh_from_db()
        self.assertEqual(self.email.status, EmailRecord.ProcessingStatus.PROCESSING)
        self.assertEqual(self.email.processing_token, newer_token)
        self.assertIsNotNone(self.email.processing_heartbeat_at)

    def test_successful_workflow_saves_results_and_only_creates_a_draft(self):
        model = self.mocked_chat_model(category='ORDER_CONFIRMATION')
        retrieved = [{
            'text': 'Orders are acknowledged after confirmation.',
            'metadata': {'source': 'faq/orders', 'document_name': 'Orders'},
            'distance': 0.1,
        }]
        retriever = Mock(return_value=retrieved)

        result = process_email_record(
            self.email.pk,
            requested_by=self.user,
            chat_model=model,
            policy_retriever=retriever,
        )

        self.assertEqual(result.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertEqual(result.category, EmailRecord.Category.ORDER_CONFIRMATION)
        self.assertEqual(
            result.classification_details['short_summary'],
            'Customer reports a damaged order.',
        )
        self.assertEqual(result.extracted_information, self.extraction_payload())
        self.assertEqual(result.retrieved_policy_context, retrieved)
        self.assertEqual(
            result.actions.get().action_type,
            EmailAction.ActionType.DRAFT_CREATED,
        )
        self.assertEqual(model.invoke.call_count, 3)
        self.assertIn('ORDER_CONFIRMATION', retriever.call_args.args[0])

    def test_repeated_processing_does_not_create_duplicate_draft_actions(self):
        model = self.mocked_chat_model()

        first_result = process_email_record(
            self.email.pk,
            requested_by=self.user,
            chat_model=model,
            policy_retriever=Mock(return_value=[]),
        )
        first_draft = first_result.response_draft

        second_result = process_email_record(
            self.email.pk,
            requested_by=self.user,
            chat_model=model,
            policy_retriever=Mock(return_value=[]),
        )

        self.assertEqual(second_result.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertEqual(second_result.response_draft, first_draft)
        self.assertEqual(second_result.actions.count(), 1)
        self.assertEqual(model.invoke.call_count, 3)

    def test_interrupted_processing_without_heartbeat_is_recovered(self):
        stale_time = timezone.now() - PROCESSING_STALE_TIMEOUT - timedelta(seconds=1)
        EmailRecord.objects.filter(pk=self.email.pk).update(
            status=EmailRecord.ProcessingStatus.PROCESSING,
            updated_at=stale_time,
        )
        model = self.mocked_chat_model()

        result = process_email_record(
            self.email.pk,
            requested_by=self.user,
            chat_model=model,
            policy_retriever=Mock(return_value=[]),
        )

        self.assertEqual(result.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertIsNone(result.processing_token)
        self.assertIsNone(result.processing_heartbeat_at)
        self.assertEqual(model.invoke.call_count, 3)
        self.assertEqual(result.actions.count(), 1)

    def test_stale_heartbeat_is_recovered_even_if_record_was_recently_updated(self):
        stale_heartbeat = timezone.now() - PROCESSING_STALE_TIMEOUT - timedelta(seconds=1)
        EmailRecord.objects.filter(pk=self.email.pk).update(
            status=EmailRecord.ProcessingStatus.PROCESSING,
            processing_token=uuid4(),
            processing_heartbeat_at=stale_heartbeat,
            updated_at=timezone.now(),
        )
        model = self.mocked_chat_model()

        result = process_email_record(
            self.email.pk,
            requested_by=self.user,
            chat_model=model,
            policy_retriever=Mock(return_value=[]),
        )

        self.assertEqual(result.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertEqual(model.invoke.call_count, 3)

    def test_recent_processing_heartbeat_is_not_reclaimed(self):
        EmailRecord.objects.filter(pk=self.email.pk).update(
            status=EmailRecord.ProcessingStatus.PROCESSING,
            processing_token=uuid4(),
            processing_heartbeat_at=timezone.now(),
            updated_at=timezone.now(),
        )
        model = Mock()

        with self.assertRaises(EmailAlreadyProcessing):
            process_email_record(
                self.email.pk,
                requested_by=self.user,
                chat_model=model,
                policy_retriever=Mock(return_value=[]),
            )

        model.invoke.assert_not_called()


class EmailWorkflowConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='concurrent@example.com',
            full_name='Concurrent User',
            password='S3cure-lantern!47-shade',
        )
        self.email = EmailRecord.objects.create(
            submitted_by=self.user,
            sender_email='customer@example.com',
            subject='Delivery question',
            body='Please provide an update about my delivery.',
            received_at=RECEIVED_AT,
        )

    def test_concurrent_request_does_not_start_duplicate_ai_processing(self):
        started = Event()
        release = Event()
        results = Queue()
        payloads = [
            SimpleNamespace(content=json.dumps({
                'category': 'DELIVERY',
                'short_summary': 'Customer asks about delivery.',
                'confidence_score': 0.9,
                'reasoning': 'The customer requests a delivery update.',
            })),
            SimpleNamespace(content=json.dumps({
                field: None for field in EXTRACTION_FIELDS
            })),
            SimpleNamespace(content='We will review your delivery request.'),
        ]
        model = Mock()
        invocation_index = 0

        def invoke(_prompt):
            nonlocal invocation_index
            current_index = invocation_index
            invocation_index += 1
            if current_index == 0:
                started.set()
                if not release.wait(timeout=10):
                    raise TimeoutError('Timed out waiting to release test workflow.')
            return payloads[current_index]

        model.invoke.side_effect = invoke

        def process_in_thread():
            close_old_connections()
            try:
                results.put(
                    process_email_record(
                        self.email.pk,
                        requested_by=self.user,
                        chat_model=model,
                        policy_retriever=Mock(return_value=[]),
                    )
                )
            except Exception as error:
                results.put(error)
            finally:
                close_old_connections()

        worker = Thread(target=process_in_thread)
        worker.start()
        try:
            self.assertTrue(started.wait(timeout=10))
            duplicate_model = Mock()
            with self.assertRaises(EmailAlreadyProcessing):
                process_email_record(
                    self.email.pk,
                    requested_by=self.user,
                    chat_model=duplicate_model,
                    policy_retriever=Mock(return_value=[]),
                )
            duplicate_model.invoke.assert_not_called()
        finally:
            release.set()
            worker.join(timeout=15)

        self.assertFalse(worker.is_alive())
        result = results.get(timeout=1)
        if isinstance(result, Exception):
            raise result
        self.assertEqual(result.status, EmailRecord.ProcessingStatus.COMPLETED)
        self.assertEqual(model.invoke.call_count, 3)
        self.assertEqual(result.actions.count(), 1)
