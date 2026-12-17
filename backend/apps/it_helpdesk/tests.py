import json
from unittest.mock import Mock, patch

import httpx
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from google.genai import errors as genai_errors

from agents.it_helpdesk_agent.clients import (
    HelpdeskProviderError,
    HelpdeskQueryEmbeddings,
    _create_helpdesk_chat_model,
    _create_helpdesk_embedding_client,
    run_helpdesk_provider_call,
)
from agents.it_helpdesk_agent.workflow import HelpdeskAnalysisError, _parse_analysis
from apps.accounts.models import User

from .models import SupportTicket


class HelpdeskProviderClientTests(SimpleTestCase):
    def test_chat_client_has_bounded_timeout_and_no_sdk_retries(self):
        _create_helpdesk_chat_model.cache_clear()
        try:
            with patch(
                'agents.it_helpdesk_agent.clients.ChatGoogleGenerativeAI'
            ) as chat_model:
                _create_helpdesk_chat_model('test-key', 'test-model')

            self.assertEqual(
                chat_model.call_args.kwargs,
                {
                    'model': 'test-model',
                    'google_api_key': 'test-key',
                    'request_timeout': 20,
                    'retries': 1,
                },
            )
        finally:
            _create_helpdesk_chat_model.cache_clear()

    def test_embedding_client_has_bounded_timeout_and_no_sdk_retries(self):
        _create_helpdesk_embedding_client.cache_clear()
        try:
            with patch('agents.it_helpdesk_agent.clients.genai.Client') as client:
                _create_helpdesk_embedding_client('test-key')

            http_options = client.call_args.kwargs['http_options']
            self.assertEqual(http_options.timeout, 20000)
            self.assertEqual(http_options.retry_options.attempts, 1)
        finally:
            _create_helpdesk_embedding_client.cache_clear()

    def test_embedding_timeout_retries_once_then_returns_controlled_error(self):
        client = Mock()
        client.models.embed_content.side_effect = httpx.ReadTimeout(
            'provider timeout'
        )

        with (
            patch('agents.it_helpdesk_agent.clients.time.sleep'),
            self.assertRaises(HelpdeskProviderError) as raised,
        ):
            HelpdeskQueryEmbeddings(client, 'test-model').embed_query('ticket')

        self.assertEqual(client.models.embed_content.call_count, 2)
        self.assertEqual(raised.exception.reason_code, 'provider_timeout')

    def test_provider_retries_only_transient_failures(self):
        with patch('agents.it_helpdesk_agent.clients.time.sleep'):
            transient = Mock(side_effect=[
                genai_errors.ServerError(503, {'message': 'unavailable'}),
                'recovered',
            ])
            self.assertEqual(
                run_helpdesk_provider_call(
                    transient,
                    stage='chat_generation',
                ),
                'recovered',
            )
            self.assertEqual(transient.call_count, 2)

            permanent = Mock(
                side_effect=genai_errors.ClientError(
                    400,
                    {'message': 'invalid request'},
                )
            )
            with self.assertRaises(HelpdeskProviderError):
                run_helpdesk_provider_call(
                    permanent,
                    stage='chat_generation',
                )
            self.assertEqual(permanent.call_count, 1)

    def test_wrapped_provider_error_logs_original_class_status_and_attempt(self):
        try:
            raise genai_errors.ServerError(
                504,
                {'message': 'private provider diagnostic'},
            )
        except genai_errors.ServerError as error:
            wrapped_error = RuntimeError(
                'private ticket content in wrapper'
            )
            wrapped_error.__cause__ = error

        operation = Mock(side_effect=wrapped_error)
        with (
            patch('agents.it_helpdesk_agent.clients.time.sleep'),
            self.assertLogs(
                'agents.it_helpdesk_agent.clients',
                level='WARNING',
            ) as logs,
            self.assertRaises(HelpdeskProviderError) as raised,
        ):
            run_helpdesk_provider_call(
                operation,
                stage='chat_generation',
            )

        output = '\n'.join(logs.output)
        self.assertEqual(raised.exception.reason_code, 'provider_unavailable')
        self.assertIn('stage=chat_generation', output)
        self.assertIn('attempt=1/2', output)
        self.assertIn('attempt=2/2', output)
        self.assertIn('provider_exception_type=ServerError', output)
        self.assertIn('provider_status_code=504', output)
        self.assertIn('reason_code=provider_unavailable', output)
        self.assertNotIn('private provider diagnostic', output)
        self.assertNotIn('private ticket content', output)
        self.assertEqual(operation.call_count, 2)


class SupportTicketAPITests(APITestCase):
    def setUp(self):
        self.admin = self.create_user('admin', User.Role.ADMIN)
        self.it = self.create_user('it', User.Role.IT)
        self.inactive_it = self.create_user(
            'inactive-it',
            User.Role.IT,
            is_active=False,
        )
        self.hr = self.create_user('hr', User.Role.HR)
        self.finance = self.create_user('finance', User.Role.FINANCE)
        self.employee = self.create_user('employee', User.Role.EMPLOYEE)
        self.list_url = reverse('it_helpdesk:ticket-list')

    @staticmethod
    def create_user(local_part, role, *, is_active=True):
        return User.objects.create_user(
            email=f'{local_part}@example.com',
            full_name=f'{local_part} user',
            password='test-password',
            role=role,
            is_active=is_active,
        )

    @staticmethod
    def ticket_data(**overrides):
        data = {
            'subject': 'Laptop cannot connect',
            'description': 'The workstation cannot connect to the office network.',
            'category': SupportTicket.Category.NETWORK,
            'priority': SupportTicket.Priority.HIGH,
        }
        data.update(overrides)
        return data

    def create_ticket(self, requester):
        return SupportTicket.objects.create(
            requester=requester,
            **self.ticket_data(),
        )

    def test_employee_hr_and_finance_can_submit_tickets(self):
        for user in (self.employee, self.hr, self.finance):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                response = self.client.post(
                    self.list_url,
                    self.ticket_data(),
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_201_CREATED)
                self.assertEqual(response.data['requester'], user.pk)
                self.assertEqual(response.data['status'], SupportTicket.Status.OPEN)
                self.assertIsNone(response.data['assigned_to'])

    def test_it_and_admin_cannot_submit_tickets(self):
        for user in (self.it, self.admin):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                response = self.client.post(
                    self.list_url,
                    self.ticket_data(),
                    format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_requesters_only_list_and_retrieve_their_own_tickets(self):
        own_ticket = self.create_ticket(self.employee)
        other_ticket = self.create_ticket(self.hr)
        self.client.force_authenticate(user=self.employee)

        list_response = self.client.get(self.list_url)
        detail_response = self.client.get(
            reverse('it_helpdesk:ticket-detail', args=(other_ticket.pk,))
        )
        own_detail_response = self.client.get(
            reverse('it_helpdesk:ticket-detail', args=(own_ticket.pk,))
        )

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in list_response.data], [own_ticket.pk])
        self.assertEqual(detail_response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(own_detail_response.status_code, status.HTTP_200_OK)

    def test_it_and_admin_can_view_all_tickets(self):
        self.create_ticket(self.employee)
        self.create_ticket(self.hr)
        self.create_ticket(self.finance)

        for user in (self.it, self.admin):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                response = self.client.get(self.list_url)
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(len(response.data), 3)


    def test_only_it_can_update_ticket_status(self):
        ticket = self.create_ticket(self.employee)
        url = reverse('it_helpdesk:ticket-status', args=(ticket.pk,))
        data = {'status': SupportTicket.Status.IN_PROGRESS}

        self.client.force_authenticate(user=self.employee)
        self.assertEqual(
            self.client.patch(url, data, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.patch(url, data, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.it)
        response = self.client.patch(url, data, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], SupportTicket.Status.IN_PROGRESS)

    def test_only_active_it_users_can_be_assigned(self):
        ticket = self.create_ticket(self.employee)
        url = reverse('it_helpdesk:ticket-assignment', args=(ticket.pk,))
        self.client.force_authenticate(user=self.it)

        for user in (self.employee, self.inactive_it):
            with self.subTest(assigned_user=user.email):
                response = self.client.patch(
                    url,
                    {'assigned_to': user.pk},
                    format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        response = self.client.patch(
            url,
            {'assigned_to': self.it.pk},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['assigned_to'], self.it.pk)

    def test_resolution_information_marks_ticket_resolved(self):
        ticket = self.create_ticket(self.employee)
        self.client.force_authenticate(user=self.it)
        response = self.client.patch(
            reverse('it_helpdesk:ticket-resolution', args=(ticket.pk,)),
            {'resolution': 'Network adapter reset and connection verified.'},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], SupportTicket.Status.RESOLVED)
        self.assertEqual(
            response.data['resolution'],
            'Network adapter reset and connection verified.',
        )
        self.assertIsNotNone(response.data['resolved_at'])

    @staticmethod
    def mocked_analysis_model(**overrides):
        payload = {
            'category': SupportTicket.Category.NETWORK,
            'priority': SupportTicket.Priority.HIGH,
            'summary': 'The workstation cannot connect to the office network.',
            'suggested_troubleshooting_steps': [
                'Check the network adapter connection.',
            ],
            'human_intervention_required': False,
            'confidence_level': 'HIGH',
        }
        payload.update(overrides)
        model = Mock()
        model.invoke.return_value = Mock(content=json.dumps(payload))
        return model

    def test_analysis_parser_accepts_langchain_text_blocks(self):
        json_content = self.mocked_analysis_model().invoke.return_value.content
        response = Mock(
            content=[
                {'type': 'text', 'text': json_content[:20]},
                {
                    'type': 'text',
                    'text': json_content[20:],
                    'extras': {'signature': 'test-signature'},
                },
            ]
        )

        analysis = _parse_analysis(response)

        self.assertEqual(analysis['category'], SupportTicket.Category.NETWORK)
        self.assertEqual(analysis['priority'], SupportTicket.Priority.HIGH)

    def test_analysis_parser_rejects_malformed_or_non_text_blocks(self):
        invalid_content_values = (
            [],
            [{}],
            [{'type': 'text'}],
            [{'type': 'text', 'text': ''}],
            [{'type': 'image', 'data': 'unsupported'}],
            [{'type': 'text', 'text': 'not JSON'}],
            '',
            None,
            123,
        )

        for content in invalid_content_values:
            with self.subTest(content_type=type(content).__name__):
                with self.assertRaises(HelpdeskAnalysisError):
                    _parse_analysis(Mock(content=content))

    @staticmethod
    def it_knowledge():
        return [{
            'text': 'Check the network adapter connection before escalating.',
            'metadata': {
                'agent_type': 'it_helpdesk',
                'document_name': 'Network troubleshooting',
                'source': 'it/network-troubleshooting',
            },
            'distance': 0.1,
        }]

    def test_analysis_classifies_ticket_and_saves_suggestion(self):
        ticket = self.create_ticket(self.employee)
        model = self.mocked_analysis_model()
        retriever = Mock(
            return_value=self.it_knowledge()
            + [
                {
                    'text': 'Email-specific instructions must not be used.',
                    'metadata': {
                        'agent_type': 'email',
                        'document_name': 'Email knowledge',
                        'source': 'email/help',
                    },
                    'distance': 0.1,
                },
                {
                    'text': 'Finance-specific instructions must not be used.',
                    'metadata': {
                        'agent_type': 'finance',
                        'document_name': 'Finance knowledge',
                        'source': 'finance/help',
                    },
                    'distance': 0.1,
                },
            ]
        )
        self.client.force_authenticate(user=self.employee)

        with (
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                side_effect=retriever,
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['analysis']['category'], 'NETWORK')
        self.assertEqual(response.data['analysis']['priority'], 'HIGH')
        self.assertEqual(
            response.data['analysis']['suggested_troubleshooting_steps'],
            ['Check the network adapter connection.'],
        )
        retriever.assert_called_once()
        self.assertEqual(
            retriever.call_args.kwargs['filters'],
            {'agent_type': 'it_helpdesk'},
        )
        self.assertNotIn('Email-specific instructions', model.invoke.call_args.args[0])
        self.assertNotIn('Finance-specific instructions', model.invoke.call_args.args[0])
        ticket.refresh_from_db()
        self.assertEqual(ticket.category, SupportTicket.Category.NETWORK)
        self.assertEqual(ticket.priority, SupportTicket.Priority.HIGH)
        self.assertIn(
            'Check the network adapter connection.',
            ticket.ai_suggested_solution,
        )
        self.assertEqual(ticket.status, SupportTicket.Status.OPEN)
        self.assertIsNone(ticket.assigned_to)

    def test_invalid_rag_results_log_safe_diagnostics(self):
        ticket = self.create_ticket(self.employee)
        ticket.description = 'private ticket description marker'
        ticket.save(update_fields=('description',))
        self.client.force_authenticate(user=self.employee)

        with (
            self.assertLogs('apps.it_helpdesk.views', level='WARNING') as logs,
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=Mock(),
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=[{'text': 'private retrieved document marker'}],
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        log_output = '\n'.join(logs.output)
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data,
            {'detail': 'IT knowledge retrieval returned invalid results.'},
        )
        self.assertIn('stage=rag_result_validation', log_output)
        self.assertIn('reason_code=invalid_rag_result', log_output)
        self.assertIn('exception_type=HelpdeskAnalysisError', log_output)
        self.assertNotIn(ticket.description, log_output)
        self.assertNotIn('private retrieved document marker', log_output)

    def test_invalid_gemini_response_logs_safe_diagnostics(self):
        ticket = self.create_ticket(self.employee)
        ticket.description = 'private ticket description marker'
        ticket.save(update_fields=('description',))
        model = Mock()
        model.invoke.return_value = Mock(
            content='private Gemini response marker is not JSON'
        )
        self.client.force_authenticate(user=self.employee)

        with (
            self.assertLogs('apps.it_helpdesk.views', level='WARNING') as logs,
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=self.it_knowledge(),
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        log_output = '\n'.join(logs.output)
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data,
            {'detail': 'The AI returned an invalid analysis.'},
        )
        self.assertIn('stage=gemini_response_validation', log_output)
        self.assertIn('reason_code=invalid_gemini_response', log_output)
        self.assertIn('exception_type=HelpdeskAnalysisError', log_output)
        self.assertNotIn(ticket.description, log_output)
        self.assertNotIn('private Gemini response marker', log_output)

    def test_missing_knowledge_returns_notice_without_unverified_steps(self):
        ticket = self.create_ticket(self.employee)
        model = self.mocked_analysis_model(
            suggested_troubleshooting_steps=['Restart the network equipment.'],
            human_intervention_required=False,
        )
        self.client.force_authenticate(user=self.employee)

        with (
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=[],
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data['analysis']['suggested_troubleshooting_steps'],
            [],
        )
        self.assertTrue(response.data['analysis']['human_intervention_required'])
        self.assertFalse(response.data['analysis']['knowledge_found'])
        self.assertTrue(
            response.data['analysis']['no_verified_internal_solution']
        )
        ticket.refresh_from_db()
        self.assertIn(
            'No verified internal solution was found.',
            ticket.ai_suggested_solution,
        )
        self.assertNotIn('Restart the network equipment.', ticket.ai_suggested_solution)

    def test_low_confidence_analysis_requires_human_intervention(self):
        ticket = self.create_ticket(self.employee)
        model = self.mocked_analysis_model(
            category=SupportTicket.Category.OTHER,
            priority=SupportTicket.Priority.MEDIUM,
            suggested_troubleshooting_steps=[],
            human_intervention_required=False,
            confidence_level='LOW',
        )
        self.client.force_authenticate(user=self.employee)

        with (
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=self.it_knowledge(),
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['analysis']['confidence_level'], 'LOW')
        self.assertTrue(response.data['analysis']['human_intervention_required'])

    def test_embedding_timeout_returns_502_without_changing_ticket(self):
        ticket = self.create_ticket(self.employee)
        ticket.category = SupportTicket.Category.SOFTWARE
        ticket.priority = SupportTicket.Priority.LOW
        ticket.ai_suggested_solution = 'Existing suggestion'
        ticket.save(
            update_fields=('category', 'priority', 'ai_suggested_solution')
        )
        client = Mock()
        client.models.embed_content.side_effect = httpx.ReadTimeout(
            'provider timeout'
        )
        embeddings = HelpdeskQueryEmbeddings(client, 'test-embedding-model')

        def retrieve_with_timed_out_embedding(*args, **kwargs):
            embeddings.embed_query(args[0])

        self.client.force_authenticate(user=self.employee)
        with (
            self.assertLogs('apps.it_helpdesk.views', level='WARNING') as logs,
            patch('agents.it_helpdesk_agent.clients.time.sleep'),
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=Mock(),
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                side_effect=retrieve_with_timed_out_embedding,
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data,
            {'detail': 'IT knowledge retrieval timed out. Please try again.'},
        )
        self.assertIn('reason_code=provider_timeout', '\n'.join(logs.output))
        self.assertEqual(client.models.embed_content.call_count, 2)
        ticket.refresh_from_db()
        self.assertEqual(ticket.category, SupportTicket.Category.SOFTWARE)
        self.assertEqual(ticket.priority, SupportTicket.Priority.LOW)
        self.assertEqual(ticket.ai_suggested_solution, 'Existing suggestion')
        self.assertEqual(ticket.status, SupportTicket.Status.OPEN)

    def test_chat_timeout_returns_502_without_changing_ticket(self):
        ticket = self.create_ticket(self.employee)
        ticket.ai_suggested_solution = 'Existing suggestion'
        ticket.save(update_fields=('ai_suggested_solution',))
        model = Mock()
        model.invoke.side_effect = httpx.ReadTimeout('provider timeout')
        self.client.force_authenticate(user=self.employee)

        with (
            self.assertLogs('apps.it_helpdesk.views', level='WARNING') as logs,
            patch('agents.it_helpdesk_agent.clients.time.sleep'),
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=self.it_knowledge(),
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data,
            {'detail': 'AI ticket analysis timed out. Please try again.'},
        )
        self.assertIn('reason_code=provider_timeout', '\n'.join(logs.output))
        self.assertEqual(model.invoke.call_count, 2)
        ticket.refresh_from_db()
        self.assertEqual(ticket.ai_suggested_solution, 'Existing suggestion')
        self.assertEqual(ticket.status, SupportTicket.Status.OPEN)

    def test_chat_503_and_504_return_502_without_retrying_other_errors(self):
        for provider_status in (503, 504):
            with self.subTest(provider_status=provider_status):
                ticket = self.create_ticket(self.employee)
                ticket.ai_suggested_solution = 'Existing suggestion'
                ticket.save(update_fields=('ai_suggested_solution',))
                model = Mock()
                model.invoke.side_effect = genai_errors.ServerError(
                    provider_status,
                    {'message': 'temporarily unavailable'},
                )
                self.client.force_authenticate(user=self.employee)

                with (
                    self.assertLogs(
                        'apps.it_helpdesk.views',
                        level='WARNING',
                    ),
                    patch('agents.it_helpdesk_agent.clients.time.sleep'),
                    patch(
                        'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                        return_value=model,
                    ),
                    patch(
                        'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                        return_value=self.it_knowledge(),
                    ),
                ):
                    response = self.client.post(
                        reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
                    )

                self.assertEqual(
                    response.status_code,
                    status.HTTP_502_BAD_GATEWAY,
                )
                self.assertEqual(
                    response.data,
                    {
                        'detail': (
                            'AI ticket analysis is temporarily unavailable. '
                            'Please try again.'
                        )
                    },
                )
                self.assertEqual(model.invoke.call_count, 2)
                ticket.refresh_from_db()
                self.assertEqual(
                    ticket.ai_suggested_solution,
                    'Existing suggestion',
                )
                self.assertEqual(ticket.status, SupportTicket.Status.OPEN)

    def test_only_accessible_users_can_analyze_ticket(self):
        ticket = self.create_ticket(self.hr)
        url = reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
        unauthenticated_response = self.client.post(url)
        self.assertEqual(
            unauthenticated_response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.client.force_authenticate(user=self.employee)

        with (
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model'
            ) as model,
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever'
            ) as retriever,
        ):
            response = self.client.post(url)

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        model.assert_not_called()
        retriever.assert_not_called()

    def test_it_user_can_analyze_another_users_ticket(self):
        ticket = self.create_ticket(self.employee)
        self.client.force_authenticate(user=self.it)
        model = self.mocked_analysis_model()

        with (
            patch(
                'agents.it_helpdesk_agent.workflow.get_helpdesk_chat_model',
                return_value=model,
            ),
            patch(
                'agents.it_helpdesk_agent.workflow._default_knowledge_retriever',
                return_value=self.it_knowledge(),
            ),
        ):
            response = self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)


class KnowledgeDocumentAPITests(APITestCase):
    def setUp(self):
        self.admin = self.create_user('admin', User.Role.ADMIN)
        self.other_roles = [
            self.create_user('employee', User.Role.EMPLOYEE),
            self.create_user('hr', User.Role.HR),
            self.create_user('finance', User.Role.FINANCE),
            self.create_user('it', User.Role.IT),
        ]
        self.upload_url = reverse('it_helpdesk:knowledge-document-upload')
        self.list_url = reverse('it_helpdesk:knowledge-document-list')

    @staticmethod
    def create_user(local_part, role):
        return User.objects.create_user(
            email=f'{local_part}@example.com',
            full_name=f'{local_part} user',
            password='test-password',
            role=role,
        )

    def upload(
        self,
        name='network-guide.txt',
        content=b'Network troubleshooting steps.',
    ):
        return self.client.post(
            self.upload_url,
            {'file': SimpleUploadedFile(name, content)},
            format='multipart',
        )

    def test_admin_upload_indexes_document_as_helpdesk_knowledge(self):
        self.client.force_authenticate(user=self.admin)
        store = Mock()
        store.add_documents.return_value = 1

        with patch(
            'apps.it_helpdesk.views.ChromaVectorStore',
            return_value=store,
        ):
            response = self.upload()

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            response.data,
            {'document_name': 'network-guide.txt', 'indexed_chunks': 1},
        )
        chunks = store.add_documents.call_args.args[0]
        self.assertEqual(chunks[0].text, 'Network troubleshooting steps.')
        self.assertEqual(
            chunks[0].metadata['source'],
            'it_helpdesk_documents/network-guide.txt',
        )
        self.assertEqual(chunks[0].metadata['agent_type'], 'it_helpdesk')
        store.add_documents.assert_called_once_with(
            chunks,
            agent_type='it_helpdesk',
        )

    def test_upload_requires_authentication_and_admin_role(self):
        with (
            patch('apps.it_helpdesk.views.process_uploaded_document') as process,
            patch('apps.it_helpdesk.views.ChromaVectorStore') as store,
        ):
            self.assertEqual(
                self.upload().status_code,
                status.HTTP_401_UNAUTHORIZED,
            )
            for user in self.other_roles:
                with self.subTest(role=user.role):
                    self.client.force_authenticate(user=user)
                    response = self.upload()
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_403_FORBIDDEN,
                    )

        process.assert_not_called()
        store.assert_not_called()

    def test_upload_rejects_unsupported_empty_corrupt_and_oversized_files(self):
        self.client.force_authenticate(user=self.admin)
        invalid_files = (
            ('guide.docx', b'document'),
            ('empty.txt', b' \t\n'),
            ('corrupt.pdf', b'not a PDF'),
            ('invalid-encoding.txt', b'\xff'),
        )
        for name, content in invalid_files:
            with self.subTest(filename=name):
                with patch('apps.it_helpdesk.views.ChromaVectorStore') as store:
                    response = self.upload(name, content)
                self.assertEqual(
                    response.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                store.assert_not_called()

        with (
            patch(
                'document_processing.processor.MAX_DOCUMENT_SIZE_BYTES',
                32,
            ),
            patch('apps.it_helpdesk.views.ChromaVectorStore') as store,
        ):
            response = self.upload('large.txt', b'x' * 33)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('size limit', response.data['detail'])
        store.assert_not_called()

    def test_document_list_is_deduplicated_and_isolated_to_helpdesk(self):
        self.client.force_authenticate(user=self.admin)
        store = Mock()
        store.collection.get.return_value = {
            'metadatas': [
                {
                    'agent_type': 'it_helpdesk',
                    'document_name': 'Network guide',
                    'source': 'it_helpdesk_documents/network.txt',
                },
                {
                    'agent_type': 'it_helpdesk',
                    'document_name': 'Network guide',
                    'source': 'it_helpdesk_documents/network.txt',
                },
                {
                    'agent_type': 'email',
                    'document_name': 'Email policy',
                    'source': 'company_documents/email.txt',
                },
                {
                    'agent_type': 'hr',
                    'document_name': 'HR policy',
                    'source': 'company_documents/hr.txt',
                },
                {
                    'agent_type': 'finance',
                    'document_name': 'Finance procedure',
                    'source': 'company_documents/finance.txt',
                },
            ],
        }

        with patch(
            'apps.it_helpdesk.views.ChromaVectorStore',
            return_value=store,
        ):
            response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data['documents'],
            [{
                'document_name': 'Network guide',
                'source': 'it_helpdesk_documents/network.txt',
            }],
        )
        store.collection.get.assert_called_once_with(
            where={'agent_type': 'it_helpdesk'},
            include=['metadatas'],
        )

    def test_document_listing_requires_admin(self):
        self.assertEqual(
            self.client.get(self.list_url).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        self.client.force_authenticate(user=self.other_roles[0])
        with patch('apps.it_helpdesk.views.ChromaVectorStore') as store:
            response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        store.assert_not_called()
