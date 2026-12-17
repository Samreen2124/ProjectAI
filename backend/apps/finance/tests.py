from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone as django_timezone
from google.genai import errors as genai_errors
import httpx
from langchain_google_genai.chat_models import (
    GoogleAPIError,
    GoogleAuthenticationError,
    GoogleModelNotFoundError,
    GooglePermissionDeniedError,
    GoogleRateLimitError,
    GoogleTimeoutError,
)
from langchain_core.messages import AIMessage
import pymupdf
from docx import Document as DocxDocument
from rest_framework import status
from rest_framework.test import APITestCase

from agents.finance_agent.workflow import (
    FINANCE_GEMINI_FALLBACK_MODEL,
    FINANCE_GEMINI_PRIMARY_MODEL,
    FINANCE_GEMINI_WORKFLOW_BUDGET_SECONDS,
    InvoiceExtractionUnavailableError,
    _invoke_finance_model,
    get_finance_chat_model,
)
from document_processing import MAX_DOCUMENT_SIZE_BYTES
from .models import Invoice, invoice_upload_path
from .permissions import IsAdminOrFinanceRole
from .serializers import InvoiceSerializer


User = get_user_model()


class InvoiceModelTests(TestCase):
    def setUp(self):
        self.finance_user = User.objects.create_user(
            email='finance@example.com',
            full_name='Finance User',
            password='S3cure-lantern!47-shade',
            role=User.Role.FINANCE,
        )

    def create_invoice(self, **overrides):
        data = {
            'uploaded_by': self.finance_user,
            'invoice_file': 'invoices/opaque.pdf',
            'original_filename': 'vendor-invoice.pdf',
        }
        data.update(overrides)
        return Invoice.objects.create(**data)

    def test_invoice_creation_records_uploader_and_defaults_statuses(self):
        invoice = self.create_invoice()

        self.assertEqual(invoice.uploaded_by, self.finance_user)
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.PENDING)
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)
        self.assertEqual(invoice.line_items, [])
        self.assertEqual(invoice.extracted_data, {})
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)
        self.assertIsNone(invoice.reviewed_by)
        self.assertIsNone(invoice.reviewed_at)

    def test_invoice_fields_allow_optional_values_to_be_absent(self):
        invoice = self.create_invoice()

        self.assertEqual(invoice.vendor_gstin, '')
        self.assertEqual(invoice.purchase_order_number, '')
        self.assertIsNone(invoice.invoice_date)
        self.assertIsNone(invoice.due_date)
        self.assertIsNone(invoice.subtotal)
        self.assertIsNone(invoice.tax_amount)
        self.assertIsNone(invoice.total_amount)

    def test_private_storage_uses_opaque_name_and_has_no_public_url(self):
        path = invoice_upload_path(None, 'vendor invoice.PDF')
        storage = Invoice._meta.get_field('invoice_file').storage
        hr_storage_path = Path(__file__).resolve().parents[2] / 'private_uploads' / 'hr_screening'

        self.assertRegex(path, r'^invoices/[0-9a-f]{32}\.pdf$')
        self.assertNotIn('vendor', path)
        self.assertNotEqual(storage.location, hr_storage_path)
        self.assertEqual(Path(storage.location).name, 'finance')
        with self.assertRaises(ValueError):
            storage.url(path)

    def test_extraction_changes_do_not_change_human_review_decision(self):
        reviewed_at = datetime(2026, 12, 12, tzinfo=timezone.utc)
        invoice = self.create_invoice(
            review_status=Invoice.ReviewStatus.APPROVED,
            reviewed_by=self.finance_user,
            reviewed_at=reviewed_at,
        )

        invoice.extracted_data = {'vendor_name': 'Example Vendor'}
        invoice.extraction_status = Invoice.ExtractionStatus.COMPLETED
        invoice.save(update_fields=('extracted_data', 'extraction_status', 'updated_at'))
        invoice.refresh_from_db()

        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.APPROVED)
        self.assertEqual(invoice.reviewed_by, self.finance_user)
        self.assertEqual(invoice.reviewed_at, reviewed_at)

    def test_serializer_never_exposes_file_storage_path_or_public_url(self):
        invoice = self.create_invoice()

        data = InvoiceSerializer(invoice).data

        self.assertNotIn('invoice_file', data)
        self.assertNotIn('file', data)
        self.assertNotIn('url', data)
        self.assertTrue(data['has_invoice_file'])
        self.assertEqual(data['original_filename'], 'vendor-invoice.pdf')


class FinancePermissionTests(SimpleTestCase):
    def test_finance_permission_allows_only_admin_and_finance(self):
        permission = IsAdminOrFinanceRole()

        for role in User.Role.values:
            request = SimpleNamespace(
                user=SimpleNamespace(
                    is_authenticated=True,
                    is_active=True,
                    role=role,
                )
            )
            with self.subTest(role=role):
                self.assertEqual(
                    permission.has_permission(request, None),
                    role in {User.Role.ADMIN, User.Role.FINANCE},
                )


class InvoiceAPITests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email='admin@example.com',
            full_name='Admin User',
            password='S3cure-lantern!47-shade',
            role=User.Role.ADMIN,
        )
        self.finance = User.objects.create_user(
            email='finance@example.com',
            full_name='Finance User',
            password='S3cure-lantern!47-shade',
            role=User.Role.FINANCE,
        )
        self.hr = User.objects.create_user(
            email='hr@example.com',
            full_name='HR User',
            password='S3cure-lantern!47-shade',
            role=User.Role.HR,
        )
        self.it = User.objects.create_user(
            email='it@example.com',
            full_name='IT User',
            password='S3cure-lantern!47-shade',
            role=User.Role.IT,
        )
        self.employee = User.objects.create_user(
            email='employee@example.com',
            full_name='Employee User',
            password='S3cure-lantern!47-shade',
            role=User.Role.EMPLOYEE,
        )
        self.upload_url = reverse('finance:invoice-upload')
        self.list_url = reverse('finance:invoice-list')

    def tearDown(self):
        for invoice in Invoice.objects.all():
            if invoice.invoice_file:
                invoice.invoice_file.delete(save=False)
        super().tearDown()

    @staticmethod
    def pdf_content(text='Invoice INV-1001'):
        document = pymupdf.open()
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
        content = document.tobytes()
        document.close()
        return content

    @staticmethod
    def docx_content(text='Invoice INV-1002'):
        document = DocxDocument()
        if text:
            document.add_paragraph(text)
        content = BytesIO()
        document.save(content)
        return content.getvalue()

    def upload(self, filename, content, *, user=None):
        if user is not None:
            self.client.force_authenticate(user=user)
        return self.client.post(
            self.upload_url,
            {'file': SimpleUploadedFile(filename, content)},
            format='multipart',
        )

    def create_invoice(self, user, **overrides):
        data = {
            'uploaded_by': user,
            'invoice_file': 'invoices/opaque.pdf',
            'original_filename': 'invoice.pdf',
        }
        data.update(overrides)
        return Invoice.objects.create(**data)

    def test_finance_user_can_upload_pdf_and_text_is_saved_as_pending(self):
        self.client.force_authenticate(user=self.finance)

        response = self.upload('invoice.pdf', self.pdf_content())

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(pk=response.data['id'])
        self.assertEqual(invoice.uploaded_by, self.finance)
        self.assertIn('Invoice INV-1001', invoice.extracted_text)
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.PENDING)
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)

    def test_admin_can_upload_docx_invoice(self):
        self.client.force_authenticate(user=self.admin)

        response = self.upload('invoice.docx', self.docx_content())

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        invoice = Invoice.objects.get(pk=response.data['id'])
        self.assertEqual(invoice.uploaded_by, self.admin)
        self.assertIn('Invoice INV-1002', invoice.extracted_text)

    def test_upload_rejects_unsupported_extension(self):
        self.client.force_authenticate(user=self.finance)

        response = self.upload('invoice.txt', b'Invoice text')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_upload_rejects_oversized_file(self):
        self.client.force_authenticate(user=self.finance)

        response = self.upload(
            'invoice.pdf',
            b'x' * (MAX_DOCUMENT_SIZE_BYTES + 1),
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('file', response.data)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_upload_rejects_corrupt_pdf_and_docx(self):
        self.client.force_authenticate(user=self.finance)

        for filename, content in (
            ('corrupt.pdf', b'%PDF-1.7 not a valid PDF'),
            ('corrupt.docx', b'not a valid DOCX package'),
        ):
            with self.subTest(filename=filename):
                response = self.upload(filename, content)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('file', response.data)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_upload_rejects_valid_documents_without_extractable_text(self):
        self.client.force_authenticate(user=self.finance)

        for filename, content in (
            ('empty.pdf', self.pdf_content(text='')),
            ('empty.docx', self.docx_content(text='')),
        ):
            with self.subTest(filename=filename):
                response = self.upload(filename, content)

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('file', response.data)
        self.assertEqual(Invoice.objects.count(), 0)

    def test_list_is_shared_filters_status_and_orders_newest_first(self):
        older_invoice = self.create_invoice(self.finance)
        approved_invoice = self.create_invoice(
            self.admin,
            extraction_status=Invoice.ExtractionStatus.COMPLETED,
            review_status=Invoice.ReviewStatus.APPROVED,
            reviewed_by=self.admin,
            reviewed_at=django_timezone.now(),
        )
        Invoice.objects.filter(pk=older_invoice.pk).update(
            created_at=django_timezone.now() - timedelta(days=1)
        )

        self.client.force_authenticate(user=self.finance)
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            [row['id'] for row in response.data],
            [approved_invoice.pk, older_invoice.pk],
        )

        filtered_response = self.client.get(
            self.list_url,
            {'review_status': Invoice.ReviewStatus.APPROVED},
        )
        self.assertEqual(
            [row['id'] for row in filtered_response.data],
            [approved_invoice.pk],
        )
        extraction_response = self.client.get(
            self.list_url,
            {'extraction_status': Invoice.ExtractionStatus.COMPLETED},
        )
        self.assertEqual(
            [row['id'] for row in extraction_response.data],
            [approved_invoice.pk],
        )

    def test_detail_returns_extracted_text_without_file_path_or_url(self):
        self.client.force_authenticate(user=self.finance)
        upload_response = self.upload('invoice.pdf', self.pdf_content())
        invoice = Invoice.objects.get(pk=upload_response.data['id'])

        self.client.force_authenticate(user=self.admin)
        detail_response = self.client.get(
            reverse('finance:invoice-detail', args=(invoice.pk,))
        )
        list_response = self.client.get(self.list_url)

        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertIn('Invoice INV-1001', detail_response.data['extracted_text'])
        self.assertEqual(detail_response.data['extraction_status'], 'PENDING')
        self.assertNotIn('invoice_file', detail_response.data)
        self.assertNotIn('extracted_text', list_response.data[0])
        self.assertNotIn(invoice.invoice_file.name, str(detail_response.data))
        self.assertNotIn('url', detail_response.data)

    def test_invalid_status_filter_is_rejected(self):
        self.client.force_authenticate(user=self.finance)

        response = self.client.get(self.list_url, {'review_status': 'INVALID'})

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('review_status', response.data)

    def test_unauthenticated_and_non_finance_roles_cannot_access_api(self):
        detail_url = reverse('finance:invoice-detail', args=(999999,))
        self.client.force_authenticate(user=None)
        for method, url, data in (
            ('get', self.list_url, None),
            ('get', detail_url, None),
            ('post', self.upload_url, {}),
        ):
            with self.subTest(method=method, url=url, user='anonymous'):
                response = getattr(self.client, method)(
                    url,
                    data,
                    format='multipart' if method == 'post' else None,
                )
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        for user in (self.hr, self.it, self.employee):
            self.client.force_authenticate(user=user)
            for method, url, data in (
                ('get', self.list_url, None),
                ('get', detail_url, None),
                ('post', self.upload_url, {}),
            ):
                with self.subTest(method=method, url=url, role=user.role):
                    response = getattr(self.client, method)(
                        url,
                        data,
                        format='multipart' if method == 'post' else None,
                    )
                    self.assertEqual(
                        response.status_code,
                        status.HTTP_403_FORBIDDEN,
                    )

    @staticmethod
    def extraction_source(
        *,
        line_total='27.50',
        subtotal='25.00',
        total='27.50',
    ):
        return (
            'Acme Supplies GSTIN 22AAAAA0000A1Z5 invoice INV-1001 '
            'invoice date 2026-03-01 due date 2026-03-31 PO-42 USD '
            'Widget quantity 2 unit price 12.50 tax rate 10% tax amount 2.50 '
            f'line total {line_total} subtotal {subtotal} '
            f'total {total}'
        )

    @staticmethod
    def valid_extraction():
        return {
            'vendor_name': 'Acme Supplies',
            'vendor_gstin': '22AAAAA0000A1Z5',
            'invoice_number': 'INV-1001',
            'invoice_date': '2026-03-01',
            'due_date': '2026-03-31',
            'purchase_order_number': 'PO-42',
            'currency': 'USD',
            'line_items': [
                {
                    'description': 'Widget',
                    'quantity': 2,
                    'unit_price': 12.5,
                    'tax_rate': 10,
                    'tax_amount': 2.5,
                    'line_total': 27.5,
                }
            ],
            'subtotal': 25,
            'tax_amount': 2.5,
            'total_amount': 27.5,
            'extraction_notes': [],
        }

    def create_extraction_invoice(self, user=None, **overrides):
        data = {
            'uploaded_by': user or self.finance,
            'invoice_file': 'invoices/opaque.pdf',
            'original_filename': 'invoice.pdf',
            'extracted_text': self.extraction_source(),
        }
        data.update(overrides)
        return Invoice.objects.create(**data)

    def trigger_extraction(self, invoice, model_response):
        model = Mock()
        if isinstance(model_response, Exception):
            model.invoke.side_effect = model_response
        elif hasattr(model_response, 'content'):
            model.invoke.return_value = model_response
        else:
            model.invoke.return_value = SimpleNamespace(content=model_response)
        with patch(
            'agents.finance_agent.workflow.get_finance_chat_model',
            return_value=model,
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )
        return response, model

    def trigger_extraction_with_models(
        self,
        invoice,
        primary_model,
        fallback_model=None,
    ):
        models = {
            FINANCE_GEMINI_PRIMARY_MODEL: primary_model,
            FINANCE_GEMINI_FALLBACK_MODEL: fallback_model,
        }
        self.client.force_authenticate(user=self.finance)
        with patch(
            'agents.finance_agent.workflow.get_finance_chat_model',
            side_effect=lambda *, model_name: models[model_name],
        ) as model_factory:
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )
        return response, model_factory

    @staticmethod
    def server_error(status_code, message='temporary provider failure'):
        status_text = {
            503: 'UNAVAILABLE',
            504: 'DEADLINE_EXCEEDED',
            500: 'INTERNAL',
        }.get(status_code, 'UNKNOWN')
        return GoogleAPIError(
            status_code,
            {'error': {'status': status_text, 'message': message}},
        )

    @override_settings(
        GEMINI_API_KEY='finance-test-key',
        GEMINI_MODEL='finance-test-model',
    )
    def test_finance_model_uses_local_primary_and_bounded_timeout(self):
        with patch(
            'agents.finance_agent.workflow.ChatGoogleGenerativeAI'
        ) as model_factory:
            get_finance_chat_model()

        model_factory.assert_called_once_with(
            model=FINANCE_GEMINI_PRIMARY_MODEL,
            google_api_key='finance-test-key',
            timeout=30,
            max_retries=1,
            thinking_level='low',
        )

    @override_settings(GEMINI_API_KEY='finance-test-key')
    def test_finance_fallback_model_uses_the_same_timeout_and_retry_setting(self):
        with patch(
            'agents.finance_agent.workflow.ChatGoogleGenerativeAI'
        ) as model_factory:
            get_finance_chat_model(model_name=FINANCE_GEMINI_FALLBACK_MODEL)

        model_factory.assert_called_once_with(
            model=FINANCE_GEMINI_FALLBACK_MODEL,
            google_api_key='finance-test-key',
            timeout=30,
            max_retries=1,
            thinking_level='low',
        )

    def test_primary_success_does_not_construct_or_invoke_fallback(self):
        invoice = self.create_extraction_invoice()
        primary_model = Mock()
        primary_model.invoke.return_value = SimpleNamespace(
            content=json.dumps(self.valid_extraction())
        )
        fallback_model = Mock()
        self.client.force_authenticate(user=self.finance)

        response, model_factory = self.trigger_extraction_with_models(
            invoice,
            primary_model,
            fallback_model,
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        primary_model.invoke.assert_called_once()
        fallback_model.invoke.assert_not_called()
        self.assertEqual(
            model_factory.call_args_list,
            [call(model_name=FINANCE_GEMINI_PRIMARY_MODEL)],
        )

    def test_primary_retries_supported_transient_failures_once(self):
        transient_errors = (
            self.server_error(503),
            genai_errors.ServerError(
                503,
                {'error': {'status': 'UNAVAILABLE', 'message': 'temporary'}},
            ),
            GoogleTimeoutError('request timed out'),
            httpx.ReadTimeout('request timed out'),
            TimeoutError('request timed out'),
        )

        for error in transient_errors:
            with self.subTest(exception=type(error).__name__):
                invoice = self.create_extraction_invoice()
                primary_model = Mock()
                primary_model.invoke.side_effect = [
                    error,
                    SimpleNamespace(content=json.dumps(self.valid_extraction())),
                ]
                fallback_model = Mock()
                self.client.force_authenticate(user=self.finance)

                with (
                    patch('agents.finance_agent.workflow.random.uniform', return_value=0),
                    patch('agents.finance_agent.workflow.sleep') as sleep,
                    self.assertLogs(
                        'agents.finance_agent.workflow',
                        level='WARNING',
                    ) as logs,
                ):
                    response, model_factory = self.trigger_extraction_with_models(
                        invoice,
                        primary_model,
                        fallback_model,
                    )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(primary_model.invoke.call_count, 2)
                fallback_model.invoke.assert_not_called()
                self.assertEqual(
                    model_factory.call_args_list,
                    [call(model_name=FINANCE_GEMINI_PRIMARY_MODEL)],
                )
                sleep.assert_called_once()
                self.assertIn('stage=invoice_extraction', logs.output[0])
                self.assertIn('model=gemini-3.6-flash', logs.output[0])
                self.assertIn('attempt=1', logs.output[0])
                self.assertIn('exception_type=', logs.output[0])
                self.assertIn('status_code=', logs.output[0])

    def test_primary_504_skips_same_model_retry_and_uses_fallback_once(self):
        errors = (
            self.server_error(504),
            genai_errors.ServerError(
                504,
                {'error': {'status': 'DEADLINE_EXCEEDED', 'message': 'timeout'}},
            ),
        )

        for error in errors:
            with self.subTest(exception=type(error).__name__):
                invoice = self.create_extraction_invoice()
                primary_model = Mock()
                primary_model.invoke.side_effect = error
                fallback_model = Mock()
                fallback_model.invoke.return_value = SimpleNamespace(
                    content=json.dumps(self.valid_extraction())
                )
                self.client.force_authenticate(user=self.finance)

                with (
                    patch('agents.finance_agent.workflow.sleep') as sleep,
                    self.assertLogs(
                        'agents.finance_agent.workflow',
                        level='INFO',
                    ) as logs,
                ):
                    response, model_factory = self.trigger_extraction_with_models(
                        invoice,
                        primary_model,
                        fallback_model,
                    )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                primary_model.invoke.assert_called_once()
                fallback_model.invoke.assert_called_once()
                sleep.assert_not_called()
                self.assertEqual(
                    model_factory.call_args_list,
                    [
                        call(model_name=FINANCE_GEMINI_PRIMARY_MODEL),
                        call(model_name=FINANCE_GEMINI_FALLBACK_MODEL),
                    ],
                )
                self.assertIn(
                    'model=gemini-3.8-flash attempt=2',
                    '\n'.join(logs.output),
                )

    def test_primary_exhaustion_uses_fallback_once_and_validates_its_output(self):
        invoice = self.create_extraction_invoice()
        primary_model = Mock()
        primary_model.invoke.side_effect = [
            self.server_error(503),
            self.server_error(504),
        ]
        fallback_model = Mock()
        fallback_model.invoke.return_value = SimpleNamespace(
            content=json.dumps(self.valid_extraction())
        )
        self.client.force_authenticate(user=self.finance)

        with (
            patch('agents.finance_agent.workflow.random.uniform', return_value=0),
            patch('agents.finance_agent.workflow.sleep'),
            self.assertLogs('agents.finance_agent.workflow', level='INFO') as logs,
        ):
            response, model_factory = self.trigger_extraction_with_models(
                invoice,
                primary_model,
                fallback_model,
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_model.invoke.assert_called_once_with(
            primary_model.invoke.call_args.args[0]
        )
        self.assertEqual(
            model_factory.call_args_list,
            [
                call(model_name=FINANCE_GEMINI_PRIMARY_MODEL),
                call(model_name=FINANCE_GEMINI_FALLBACK_MODEL),
            ],
        )
        self.assertIn('model=gemini-3.8-flash attempt=3', '\n'.join(logs.output))
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.COMPLETED)
        self.assertEqual(invoice.total_amount, Decimal('27.50'))

    def test_fallback_failure_cleans_up_without_changing_previous_invoice_data(self):
        invoice = self.create_extraction_invoice(
            vendor_name='Previously extracted vendor',
            total_amount='15.00',
            extracted_data={'previous': 'values'},
            review_status=Invoice.ReviewStatus.ON_HOLD,
            review_notes='Awaiting a supporting document.',
            reviewed_by=self.finance,
            reviewed_at=django_timezone.now(),
        )
        previous_reviewed_at = invoice.reviewed_at
        primary_model = Mock()
        primary_model.invoke.side_effect = [
            self.server_error(503),
            self.server_error(504),
        ]
        fallback_model = Mock()
        fallback_model.invoke.side_effect = self.server_error(
            504,
            'private invoice text and confidential amount',
        )
        self.client.force_authenticate(user=self.finance)

        with (
            patch('agents.finance_agent.workflow.random.uniform', return_value=0),
            patch('agents.finance_agent.workflow.sleep'),
            self.assertLogs(
                'agents.finance_agent.workflow',
                level='ERROR',
            ) as logs,
        ):
            response, model_factory = self.trigger_extraction_with_models(
                invoice,
                primary_model,
                fallback_model,
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Invoice extraction is temporarily unavailable.',
        )
        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_model.invoke.assert_called_once()
        self.assertEqual(model_factory.call_count, 2)
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)
        self.assertEqual(invoice.vendor_name, 'Previously extracted vendor')
        self.assertEqual(invoice.total_amount, Decimal('15.00'))
        self.assertEqual(invoice.extracted_data, {'previous': 'values'})
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.ON_HOLD)
        self.assertEqual(invoice.review_notes, 'Awaiting a supporting document.')
        self.assertEqual(invoice.reviewed_by, self.finance)
        self.assertEqual(invoice.reviewed_at, previous_reviewed_at)
        log_output = '\n'.join(logs.output)
        self.assertIn('model=gemini-3.8-flash', log_output)
        self.assertIn('attempt=3', log_output)
        self.assertIn('status_code=504', log_output)
        self.assertNotIn('private invoice text', log_output)
        self.assertNotIn('confidential amount', log_output)

    def test_nontransient_provider_and_model_errors_do_not_retry_or_fallback(self):
        nontransient_errors = (
            GoogleAuthenticationError('authentication rejected'),
            GooglePermissionDeniedError('permission denied'),
            GoogleRateLimitError('quota exhausted'),
            GoogleModelNotFoundError('model not found'),
            self.server_error(500),
            RuntimeError('unknown provider error'),
        )

        for error in nontransient_errors:
            with self.subTest(exception=type(error).__name__):
                invoice = self.create_extraction_invoice()
                primary_model = Mock()
                primary_model.invoke.side_effect = error
                fallback_model = Mock()
                self.client.force_authenticate(user=self.finance)

                response, model_factory = self.trigger_extraction_with_models(
                    invoice,
                    primary_model,
                    fallback_model,
                )

                self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
                self.assertEqual(primary_model.invoke.call_count, 1)
                fallback_model.invoke.assert_not_called()
                self.assertEqual(
                    model_factory.call_args_list,
                    [call(model_name=FINANCE_GEMINI_PRIMARY_MODEL)],
                )

    def test_invalid_fallback_json_is_not_retried_or_replaced(self):
        invoice = self.create_extraction_invoice()
        primary_model = Mock()
        primary_model.invoke.side_effect = [
            self.server_error(503),
            self.server_error(504),
        ]
        fallback_model = Mock()
        fallback_model.invoke.return_value = SimpleNamespace(content='{not valid json')
        self.client.force_authenticate(user=self.finance)

        with (
            patch('agents.finance_agent.workflow.random.uniform', return_value=0),
            patch('agents.finance_agent.workflow.sleep'),
            self.assertLogs(
                'agents.finance_agent.workflow',
                level='WARNING',
            ) as logs,
        ):
            response, model_factory = self.trigger_extraction_with_models(
                invoice,
                primary_model,
                fallback_model,
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Invoice extraction returned invalid data. Please retry.',
        )
        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_model.invoke.assert_called_once()
        self.assertEqual(model_factory.call_count, 2)
        self.assertTrue(
            any('validation_error=invalid_json' in line for line in logs.output)
        )

    def test_model_request_is_not_started_when_it_cannot_fit_the_budget(self):
        primary_model = Mock()
        fallback_factory = Mock()
        self.assertEqual(FINANCE_GEMINI_WORKFLOW_BUDGET_SECONDS, 105)

        with patch('agents.finance_agent.workflow.perf_counter', return_value=0):
            with self.assertRaises(InvoiceExtractionUnavailableError):
                _invoke_finance_model(
                    primary_model,
                    'private prompt',
                    fallback_chat_model_factory=fallback_factory,
                    deadline=29.99,
                )

        primary_model.invoke.assert_not_called()
        fallback_factory.assert_not_called()

    def test_fallback_is_not_constructed_when_budget_cannot_fit_its_request(self):
        primary_model = Mock()
        primary_model.invoke.side_effect = [
            self.server_error(503),
            self.server_error(504),
        ]
        fallback_factory = Mock()
        clock_values = iter([0] * 8 + [76])

        with (
            patch(
                'agents.finance_agent.workflow.perf_counter',
                side_effect=lambda: next(clock_values, 76),
            ),
            patch('agents.finance_agent.workflow.random.uniform', return_value=0),
            patch('agents.finance_agent.workflow.sleep'),
            self.assertLogs(
                'agents.finance_agent.workflow',
                level='ERROR',
            ),
        ):
            with self.assertRaises(InvoiceExtractionUnavailableError):
                _invoke_finance_model(
                    primary_model,
                    'private prompt',
                    fallback_chat_model_factory=fallback_factory,
                    deadline=105,
                )

        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_factory.assert_not_called()

    def test_model_failure_logs_do_not_include_invoice_or_prompt_content(self):
        private_text = 'private invoice body and confidential amount'
        invoice = self.create_extraction_invoice(extracted_text=private_text)
        primary_model = Mock()
        primary_model.invoke.side_effect = self.server_error(503, private_text)
        fallback_model = Mock()
        self.client.force_authenticate(user=self.finance)

        with self.assertLogs(
            'agents.finance_agent.workflow',
            level='WARNING',
        ) as logs:
            response, model_factory = self.trigger_extraction_with_models(
                invoice,
                primary_model,
                fallback_model,
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(primary_model.invoke.call_count, 2)
        fallback_model.invoke.assert_called_once()
        output = '\n'.join(logs.output)
        self.assertIn('stage=invoice_extraction', output)
        self.assertIn('model=gemini-3.6-flash', output)
        self.assertIn('attempt=1', output)
        self.assertIn('duration_ms=', output)
        self.assertIn('exception_type=GoogleAPIError', output)
        self.assertIn('status_code=503', output)
        self.assertNotIn(private_text, output)

    def test_valid_extraction_saves_fields_and_calculation_result(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.admin)

        with self.assertLogs(
            'agents.finance_agent.workflow',
            level='INFO',
        ) as logs:
            response, model = self.trigger_extraction(
                invoice,
                json.dumps(self.valid_extraction()),
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        model.invoke.assert_called_once()
        self.assertIn('model call completed: duration_ms=', logs.output[0])
        invoice.refresh_from_db()
        self.assertEqual(invoice.vendor_name, 'Acme Supplies')
        self.assertEqual(invoice.vendor_gstin, '22AAAAA0000A1Z5')
        self.assertEqual(invoice.invoice_number, 'INV-1001')
        self.assertEqual(invoice.currency, 'USD')
        self.assertEqual(str(invoice.subtotal), '25.00')
        self.assertEqual(str(invoice.tax_amount), '2.50')
        self.assertEqual(str(invoice.total_amount), '27.50')
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.COMPLETED)
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)
        self.assertFalse(
            invoice.extracted_data['financial_validation']['requires_human_review']
        )
        self.assertEqual(
            invoice.extracted_data['financial_validation']['warnings'],
            [],
        )

    def test_ai_message_text_blocks_are_joined_and_parsed(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.finance)
        response_json = json.dumps(self.valid_extraction())
        middle = len(response_json) // 2
        message = AIMessage(
            content=[
                {'type': 'text', 'text': response_json[:middle]},
                {'type': 'text', 'text': response_json[middle:]},
            ]
        )

        response, _ = self.trigger_extraction(invoice, message)

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_rupee_symbol_supports_normalized_inr_currency(self):
        self.client.force_authenticate(user=self.finance)

        for source_currency, model_currency in (('₹', 'INR'), ('INR', '₹')):
            with self.subTest(
                source_currency=source_currency,
                model_currency=model_currency,
            ):
                invoice = self.create_extraction_invoice(
                    extracted_text=self.extraction_source().replace(
                        'USD',
                        source_currency,
                    ),
                )
                payload = self.valid_extraction()
                payload['currency'] = model_currency

                response, _ = self.trigger_extraction(
                    invoice,
                    AIMessage(
                        content=[{'type': 'text', 'text': json.dumps(payload)}]
                    ),
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                invoice.refresh_from_db()
                self.assertEqual(invoice.currency, 'INR')

    def test_source_number_formatting_is_matched_as_decimal_values(self):
        cases = (
            ('14,702.00', 14702),
            ('1,23,456.78', 123456.78),
        )
        self.client.force_authenticate(user=self.finance)

        for formatted_amount, amount in cases:
            with self.subTest(formatted_amount=formatted_amount):
                invoice = self.create_extraction_invoice(
                    extracted_text=self.extraction_source(
                        subtotal=formatted_amount,
                        total=formatted_amount,
                    ),
                )
                payload = self.valid_extraction()
                payload['subtotal'] = amount
                payload['total_amount'] = amount

                response, _ = self.trigger_extraction(
                    invoice,
                    AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_explicit_unit_price_with_attached_rupee_prefix_is_supported(self):
        source = self.extraction_source(
            line_total='2,400.00',
            subtotal='2,400.00',
            total='2,400.00',
        ).replace(
            'unit price 12.50 tax rate 10% tax amount 2.50',
            'unit price Rs.1,200.00 tax rate 0% tax amount 0.00',
        )
        invoice = self.create_extraction_invoice(extracted_text=source)
        payload = self.valid_extraction()
        payload['line_items'][0].update(
            unit_price=1200,
            tax_rate=0,
            tax_amount=0,
            line_total=2400,
        )
        payload['subtotal'] = 2400
        payload['tax_amount'] = 0
        payload['total_amount'] = 2400
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        self.assertEqual(invoice.line_items[0]['unit_price'], '1200')

    def test_missing_unit_price_stays_null_and_tax_percentage_is_not_used(self):
        source = self.extraction_source(
            line_total='2.50',
            subtotal='2.50',
            total='2.50',
        ).replace(
            'unit price 12.50 tax rate 10% tax amount 2.50',
            'unit price not stated tax rate 18% tax amount 0.00',
        )
        invoice = self.create_extraction_invoice(extracted_text=source)
        payload = self.valid_extraction()
        payload['line_items'][0].update(
            unit_price=None,
            tax_rate=18,
            tax_amount=0,
            line_total=2.5,
        )
        payload['subtotal'] = 2.5
        payload['tax_amount'] = 0
        payload['total_amount'] = 2.5
        self.client.force_authenticate(user=self.finance)

        response, model = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        prompt = model.invoke.call_args.args[0]
        self.assertIn(
            'Never calculate or infer unit_price from quantity and line_total.',
            prompt,
        )
        self.assertIn(
            'Do not interpret GST, VAT, or tax percentages as unit_price.',
            prompt,
        )
        invoice.refresh_from_db()
        self.assertIsNone(invoice.line_items[0]['unit_price'])
        self.assertEqual(invoice.line_items[0]['quantity'], '2')
        self.assertEqual(invoice.line_items[0]['tax_rate'], '18')
        self.assertEqual(invoice.line_items[0]['line_total'], '2.5')
        validation = invoice.extracted_data['financial_validation']
        self.assertTrue(validation['requires_human_review'])
        self.assertEqual(
            validation['warnings'],
            [{'code': 'line_item_unit_price_unavailable', 'line_item_index': 0}],
        )

    def test_unsupported_unit_price_is_omitted_and_other_fields_are_retained(self):
        source = self.extraction_source(
            line_total='2,400.00',
            subtotal='2,400.00',
            total='2,400.00',
        ).replace(
            'unit price 12.50 tax rate 10% tax amount 2.50',
            'unit price Rs.1,200.00 tax rate 0% tax amount 0.00',
        )
        invoice = self.create_extraction_invoice(extracted_text=source)
        payload = self.valid_extraction()
        payload['line_items'][0].update(
            unit_price=200,
            tax_rate=0,
            tax_amount=0,
            line_total=2400,
        )
        payload['subtotal'] = 2400
        payload['tax_amount'] = 0
        payload['total_amount'] = 2400
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        line_item = invoice.line_items[0]
        self.assertIsNone(line_item['unit_price'])
        self.assertEqual(line_item['description'], 'Widget')
        self.assertEqual(line_item['quantity'], '2')
        self.assertEqual(line_item['tax_rate'], '0')
        self.assertEqual(line_item['tax_amount'], '0')
        self.assertEqual(line_item['line_total'], '2400')
        self.assertIn(
            'Line item 1 unit price was not supported by the invoice text '
            'and requires human verification.',
            invoice.extracted_data['extraction_notes'],
        )
        validation = invoice.extracted_data['financial_validation']
        self.assertTrue(validation['requires_human_review'])
        warning_codes = [warning['code'] for warning in validation['warnings']]
        self.assertIn('line_item_unit_price_unavailable', warning_codes)
        self.assertNotIn('line_items_subtotal_mismatch', warning_codes)

    def test_unsupported_other_financial_values_are_still_rejected(self):
        cases = (
            ('line_items.quantity', 'line_items', 'quantity'),
            ('line_items.tax_rate', 'line_items', 'tax_rate'),
            ('line_items.tax_amount', 'line_items', 'tax_amount'),
            ('line_items.line_total', 'line_items', 'line_total'),
            ('subtotal', 'invoice', 'subtotal'),
            ('tax_amount', 'invoice', 'tax_amount'),
            ('total_amount', 'invoice', 'total_amount'),
        )
        self.client.force_authenticate(user=self.finance)

        for field, location, key in cases:
            with self.subTest(field=field):
                invoice = self.create_extraction_invoice()
                payload = self.valid_extraction()
                if location == 'line_items':
                    payload['line_items'][0][key] = 999.99
                else:
                    payload[key] = 999.99

                with self.assertLogs(
                    'agents.finance_agent.workflow',
                    level='WARNING',
                ) as logs:
                    response, _ = self.trigger_extraction(
                        invoice,
                        AIMessage(
                            content=[{'type': 'text', 'text': json.dumps(payload)}]
                        ),
                    )

                self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
                self.assertIn(
                    f'validation_field={field} '
                    'validation_error=unsupported_extracted_value',
                    logs.output[0],
                )

    def test_indian_grouped_unit_price_is_supported(self):
        source = self.extraction_source(
            line_total='246913.56',
            subtotal='246913.56',
            total='246913.56',
        ).replace(
            'unit price 12.50 tax rate 10% tax amount 2.50',
            'unit price ₹1,23,456.78 tax rate 0% tax amount 0.00',
        )
        invoice = self.create_extraction_invoice(extracted_text=source)
        payload = self.valid_extraction()
        payload['line_items'][0].update(
            unit_price=123456.78,
            tax_rate=0,
            tax_amount=0,
            line_total=246913.56,
        )
        payload['subtotal'] = 246913.56
        payload['tax_amount'] = 0
        payload['total_amount'] = 246913.56
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_inferred_unprinted_unit_price_is_omitted_for_review(self):
        source = self.extraction_source(
            line_total='2,400.00',
            subtotal='2,400.00',
            total='2,400.00',
        ).replace(
            'unit price 12.50 tax rate 10% tax amount 2.50',
            'unit price not stated tax rate 0% tax amount 0.00',
        )
        invoice = self.create_extraction_invoice(extracted_text=source)
        payload = self.valid_extraction()
        payload['line_items'][0].update(
            unit_price=1200,
            tax_rate=0,
            tax_amount=0,
            line_total=2400,
        )
        payload['subtotal'] = 2400
        payload['tax_amount'] = 0
        payload['total_amount'] = 2400
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        self.assertIsNone(invoice.line_items[0]['unit_price'])
        self.assertTrue(
            invoice.extracted_data['financial_validation']['requires_human_review']
        )
        self.assertIn(
            'line_item_unit_price_unavailable',
            [
                warning['code']
                for warning in invoice.extracted_data['financial_validation']['warnings']
            ],
        )

    def test_unambiguous_date_and_gst_percentage_formats_are_supported(self):
        invoice = self.create_extraction_invoice(
            extracted_text=self.extraction_source()
            .replace('invoice date 2026-03-01', 'invoice date 31/03/2026')
            .replace('tax rate 10%', 'tax rate 18%'),
        )
        payload = self.valid_extraction()
        payload['invoice_date'] = '2026-03-31'
        payload['line_items'][0]['tax_rate'] = 18
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(
            invoice,
            AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_ambiguous_source_date_is_rejected_with_safe_field_diagnostic(self):
        invoice = self.create_extraction_invoice(
            extracted_text=self.extraction_source().replace(
                'invoice date 2026-03-01',
                'invoice date 03/04/2026',
            ),
        )
        payload = self.valid_extraction()
        payload['invoice_date'] = '2026-03-04'
        self.client.force_authenticate(user=self.finance)

        with self.assertLogs('agents.finance_agent.workflow', level='WARNING') as logs:
            response, _ = self.trigger_extraction(
                invoice,
                AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn(
            'validation_field=invoice_date '
            'validation_error=unsupported_extracted_value',
            logs.output[0],
        )
        self.assertNotIn('2026-03-04', logs.output[0])

    def test_unsupported_value_log_contains_field_and_category_only(self):
        invoice = self.create_extraction_invoice(
            extracted_text=self.extraction_source()
            + ' private invoice sentinel',
        )
        payload = self.valid_extraction()
        payload['vendor_name'] = 'Unmentioned Vendor'
        self.client.force_authenticate(user=self.finance)

        with self.assertLogs('agents.finance_agent.workflow', level='WARNING') as logs:
            response, _ = self.trigger_extraction(
                invoice,
                AIMessage(content=[{'type': 'text', 'text': json.dumps(payload)}]),
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertIn(
            'validation_field=vendor_name '
            'validation_error=unsupported_extracted_value',
            logs.output[0],
        )
        self.assertNotIn('Unmentioned Vendor', logs.output[0])
        self.assertNotIn('private invoice sentinel', logs.output[0])

    def test_invalid_ai_responses_fail_without_saving_extracted_data(self):
        missing_field = self.valid_extraction()
        del missing_field['invoice_number']
        invalid_type = self.valid_extraction()
        invalid_type['vendor_name'] = 42
        negative_amount = self.valid_extraction()
        negative_amount['total_amount'] = -1
        invalid_date = self.valid_extraction()
        invalid_date['invoice_date'] = '2026-13-40'
        invalid_line_item = self.valid_extraction()
        del invalid_line_item['line_items'][0]['quantity']
        fabricated_value = self.valid_extraction()
        fabricated_value['vendor_name'] = 'Unmentioned Vendor'

        invalid_responses = (
            ('missing field', json.dumps(missing_field)),
            ('invalid JSON', '{not valid json'),
            ('invalid type', json.dumps(invalid_type)),
            ('negative amount', json.dumps(negative_amount)),
            ('invalid date', json.dumps(invalid_date)),
            ('invalid line item', json.dumps(invalid_line_item)),
            ('unsupported value', json.dumps(fabricated_value)),
        )
        self.client.force_authenticate(user=self.finance)

        for label, content in invalid_responses:
            with self.subTest(case=label):
                invoice = self.create_extraction_invoice()
                response, _ = self.trigger_extraction(invoice, content)

                self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
                self.assertEqual(
                    response.data['detail'],
                    'Invoice extraction returned invalid data. Please retry.',
                )
                invoice.refresh_from_db()
                self.assertEqual(
                    invoice.extraction_status,
                    Invoice.ExtractionStatus.FAILED,
                )
                self.assertEqual(invoice.extracted_data, {})

    def test_line_total_mismatch_is_flagged_for_human_review(self):
        invoice = self.create_extraction_invoice(
            extracted_text=self.extraction_source(line_total='30.00'),
        )
        payload = self.valid_extraction()
        payload['line_items'][0]['line_total'] = 30
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(invoice, json.dumps(payload))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        validation = invoice.extracted_data['financial_validation']
        self.assertTrue(validation['requires_human_review'])
        self.assertIn(
            'line_total_mismatch',
            [warning['code'] for warning in validation['warnings']],
        )

    def test_subtotal_tax_total_mismatch_is_flagged_for_human_review(self):
        invoice = self.create_extraction_invoice(
            extracted_text=self.extraction_source(
                subtotal='24.00',
            ),
        )
        payload = self.valid_extraction()
        payload['subtotal'] = 24
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(invoice, json.dumps(payload))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        codes = [
            warning['code']
            for warning in invoice.extracted_data['financial_validation']['warnings']
        ]
        self.assertIn('line_items_subtotal_mismatch', codes)
        self.assertIn('subtotal_tax_total_mismatch', codes)
        self.assertTrue(
            invoice.extracted_data['financial_validation']['requires_human_review']
        )

    def test_gemini_failure_sets_failed_and_returns_generic_error(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.finance)

        with self.assertLogs(
            'agents.finance_agent.workflow',
            level='ERROR',
        ) as logs:
            response, _ = self.trigger_extraction(
                invoice,
                RuntimeError('private invoice content and provider detail'),
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Invoice extraction is temporarily unavailable.',
        )
        self.assertNotIn('private invoice content', str(response.data))
        self.assertIn('duration_ms=', logs.output[0])
        self.assertNotIn('private invoice content', logs.output[0])
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)

    def test_gemini_timeout_sets_failed_and_returns_generic_error(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.finance)

        response, _ = self.trigger_extraction(invoice, TimeoutError('request timed out'))

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Invoice extraction is temporarily unavailable.',
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)

    def test_unexpected_extraction_error_sets_failed(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.finance)

        with patch(
            'apps.finance.views.extract_invoice_information',
            side_effect=RuntimeError('private invoice content'),
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data['detail'],
            'Invoice extraction is temporarily unavailable.',
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)

    def test_approved_invoice_cannot_be_reextracted(self):
        reviewed_at = django_timezone.now()
        processing_token = uuid4()
        processing_started_at = reviewed_at - timedelta(minutes=2)
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.COMPLETED,
            review_status=Invoice.ReviewStatus.APPROVED,
            review_notes='Approved after checking the original invoice.',
            reviewed_by=self.finance,
            reviewed_at=reviewed_at,
            vendor_name='Approved Vendor',
            vendor_gstin='22AAAAA0000A1Z5',
            invoice_number='APPROVED-100',
            invoice_date=datetime(2026, 3, 1, tzinfo=timezone.utc).date(),
            due_date=datetime(2026, 3, 31, tzinfo=timezone.utc).date(),
            purchase_order_number='PO-42',
            currency='USD',
            subtotal=Decimal('25.00'),
            tax_amount=Decimal('2.50'),
            total_amount=Decimal('27.50'),
            line_items=[{'description': 'Approved item', 'quantity': 2}],
            extracted_data={'source': 'approved extraction'},
            processing_token=processing_token,
            processing_started_at=processing_started_at,
        )
        self.client.force_authenticate(user=self.finance)
        preserved_fields = (
            'extraction_status',
            'vendor_name',
            'vendor_gstin',
            'invoice_number',
            'invoice_date',
            'due_date',
            'purchase_order_number',
            'currency',
            'subtotal',
            'tax_amount',
            'total_amount',
            'line_items',
            'extracted_data',
            'review_status',
            'review_notes',
            'reviewed_by',
            'reviewed_at',
            'processing_token',
            'processing_started_at',
        )
        original_values = {
            field: getattr(invoice, field)
            for field in preserved_fields
        }

        with patch(
            'apps.finance.views.extract_invoice_information',
        ) as extraction_workflow, patch(
            'agents.finance_agent.workflow.get_finance_chat_model',
        ) as model_factory:
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(
            response.data['detail'],
            'Approved invoices cannot be re-extracted.',
        )
        extraction_workflow.assert_not_called()
        model_factory.assert_not_called()
        invoice.refresh_from_db()
        for field in preserved_fields:
            with self.subTest(field=field):
                self.assertEqual(getattr(invoice, field), original_values[field])

    def test_extraction_permission_rejects_anonymous_and_non_finance_roles(self):
        invoice = self.create_extraction_invoice()
        extract_url = reverse('finance:invoice-extract', args=(invoice.pk,))

        self.client.force_authenticate(user=None)
        anonymous_response = self.client.post(extract_url, {}, format='json')
        self.assertEqual(
            anonymous_response.status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        for user in (self.hr, self.it, self.employee):
            self.client.force_authenticate(user=user)
            with self.subTest(role=user.role):
                response = self.client.post(extract_url, {}, format='json')
                self.assertEqual(
                    response.status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_empty_stored_text_fails_without_calling_gemini(self):
        invoice = self.create_extraction_invoice(extracted_text='')
        self.client.force_authenticate(user=self.finance)
        model = Mock()
        with patch(
            'agents.finance_agent.workflow.get_finance_chat_model',
            return_value=model,
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        model.invoke.assert_not_called()
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)

    def test_invoice_already_processing_cannot_be_submitted_again(self):
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.PROCESSING,
            processing_token=uuid4(),
            processing_started_at=django_timezone.now(),
        )
        self.client.force_authenticate(user=self.finance)
        model = Mock()
        with patch(
            'agents.finance_agent.workflow.get_finance_chat_model',
            return_value=model,
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        model.invoke.assert_not_called()

    def test_stale_processing_invoice_is_recovered_and_retried(self):
        old_token = uuid4()
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.PROCESSING,
            processing_token=old_token,
            processing_started_at=django_timezone.now() - timedelta(minutes=6),
        )
        self.client.force_authenticate(user=self.finance)
        claimed_tokens = []

        def extract(claimed_invoice):
            claimed_tokens.append(claimed_invoice.processing_token)
            return {
                'invoice_fields': {'vendor_name': 'Recovered Vendor'},
                'extracted_data': {'recovered': True},
            }

        with patch(
            'apps.finance.views.extract_invoice_information',
            side_effect=extract,
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(claimed_tokens), 1)
        self.assertNotEqual(claimed_tokens[0], old_token)
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.COMPLETED)
        self.assertEqual(invoice.vendor_name, 'Recovered Vendor')
        self.assertEqual(invoice.extracted_data, {'recovered': True})
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)

    def test_stale_processing_invoice_is_recovered_on_detail_access(self):
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.PROCESSING,
            processing_token=uuid4(),
            processing_started_at=django_timezone.now() - timedelta(minutes=6),
        )
        self.client.force_authenticate(user=self.finance)

        response = self.client.get(
            reverse('finance:invoice-detail', args=(invoice.pk,)),
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data['extraction_status'],
            Invoice.ExtractionStatus.FAILED,
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)

    def test_superseded_attempt_cannot_save_success(self):
        previous_data = {'vendor_name': 'Stored Vendor'}
        invoice = self.create_extraction_invoice(
            vendor_name='Stored Vendor',
            extracted_data=previous_data,
        )
        self.client.force_authenticate(user=self.finance)
        newer_token = uuid4()

        def supersede_and_return_result(claimed_invoice):
            Invoice.objects.filter(pk=claimed_invoice.pk).update(
                extraction_status=Invoice.ExtractionStatus.PROCESSING,
                processing_token=newer_token,
                processing_started_at=django_timezone.now(),
            )
            return {
                'invoice_fields': {'vendor_name': 'Superseded Vendor'},
                'extracted_data': {'vendor_name': 'Superseded Vendor'},
            }

        with patch(
            'apps.finance.views.extract_invoice_information',
            side_effect=supersede_and_return_result,
        ):
            response = self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.PROCESSING)
        self.assertEqual(invoice.processing_token, newer_token)
        self.assertEqual(invoice.vendor_name, 'Stored Vendor')
        self.assertEqual(invoice.extracted_data, previous_data)

    def test_superseded_attempt_cannot_save_failure(self):
        invoice = self.create_extraction_invoice()
        self.client.force_authenticate(user=self.finance)
        newer_token = uuid4()

        def supersede_and_fail(claimed_invoice):
            Invoice.objects.filter(pk=claimed_invoice.pk).update(
                extraction_status=Invoice.ExtractionStatus.PROCESSING,
                processing_token=newer_token,
                processing_started_at=django_timezone.now(),
            )
            raise RuntimeError('superseded attempt failure')

        with patch(
            'apps.finance.views.extract_invoice_information',
            side_effect=supersede_and_fail,
        ):
            with self.assertLogs('apps.finance.views', level='ERROR'):
                response = self.client.post(
                    reverse('finance:invoice-extract', args=(invoice.pk,)),
                    {},
                    format='json',
                )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.PROCESSING)
        self.assertEqual(invoice.processing_token, newer_token)
        self.assertIsNotNone(invoice.processing_started_at)

    def test_failed_retry_preserves_previous_extraction_and_review_data(self):
        reviewed_at = django_timezone.now() - timedelta(days=1)
        previous_data = {'vendor_name': 'Previously extracted vendor'}
        invoice = self.create_extraction_invoice(
            vendor_name='Previously extracted vendor',
            invoice_number='PREVIOUS-100',
            extracted_data=previous_data,
            review_status=Invoice.ReviewStatus.ON_HOLD,
            review_notes='Waiting for a manual document check.',
            reviewed_by=self.finance,
            reviewed_at=reviewed_at,
        )
        self.client.force_authenticate(user=self.finance)

        with self.assertLogs('agents.finance_agent.workflow', level='ERROR'):
            response, _ = self.trigger_extraction(
                invoice,
                RuntimeError('temporary provider failure'),
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)
        self.assertEqual(invoice.vendor_name, 'Previously extracted vendor')
        self.assertEqual(invoice.invoice_number, 'PREVIOUS-100')
        self.assertEqual(invoice.extracted_data, previous_data)
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.ON_HOLD)
        self.assertEqual(invoice.review_notes, 'Waiting for a manual document check.')
        self.assertEqual(invoice.reviewed_by, self.finance)
        self.assertEqual(invoice.reviewed_at, reviewed_at)
        self.assertIsNone(invoice.processing_token)
        self.assertIsNone(invoice.processing_started_at)

    def test_review_api_supports_all_decisions_and_records_audit_fields(self):
        self.client.force_authenticate(user=self.admin)
        decisions = (
            (Invoice.ReviewStatus.APPROVED, {}),
            (Invoice.ReviewStatus.REJECTED, {'review_notes': 'Duplicate invoice.'}),
            (Invoice.ReviewStatus.ON_HOLD, {}),
        )

        for review_status, extra_data in decisions:
            with self.subTest(review_status=review_status):
                invoice = self.create_extraction_invoice(
                    extraction_status=Invoice.ExtractionStatus.COMPLETED,
                )
                response = self.client.patch(
                    reverse('finance:invoice-review', args=(invoice.pk,)),
                    {'review_status': review_status, **extra_data},
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_200_OK)
                invoice.refresh_from_db()
                self.assertEqual(invoice.review_status, review_status)
                self.assertEqual(invoice.reviewed_by, self.admin)
                self.assertIsNotNone(invoice.reviewed_at)
                self.assertEqual(response.data['reviewed_by'], self.admin.pk)
                self.assertIsNotNone(response.data['reviewed_at'])

    def test_rejection_requires_nonblank_review_notes(self):
        self.client.force_authenticate(user=self.finance)
        for notes in (None, '', '   '):
            with self.subTest(notes=notes):
                invoice = self.create_extraction_invoice(
                    extraction_status=Invoice.ExtractionStatus.COMPLETED,
                )
                payload = {'review_status': Invoice.ReviewStatus.REJECTED}
                if notes is not None:
                    payload['review_notes'] = notes
                response = self.client.patch(
                    reverse('finance:invoice-review', args=(invoice.pk,)),
                    payload,
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('review_notes', response.data)
                invoice.refresh_from_db()
                self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)
                self.assertIsNone(invoice.reviewed_by)
                self.assertIsNone(invoice.reviewed_at)

    def test_review_api_rejects_pending_as_a_decision_and_unknown_statuses(self):
        self.client.force_authenticate(user=self.finance)
        for invalid_status in (Invoice.ReviewStatus.PENDING, 'INVALID'):
            with self.subTest(review_status=invalid_status):
                invoice = self.create_extraction_invoice(
                    extraction_status=Invoice.ExtractionStatus.COMPLETED,
                )
                response = self.client.patch(
                    reverse('finance:invoice-review', args=(invoice.pk,)),
                    {'review_status': invalid_status},
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('review_status', response.data)

    def test_incomplete_or_failed_extraction_blocks_approval(self):
        self.client.force_authenticate(user=self.finance)
        for extraction_status in (
            Invoice.ExtractionStatus.PENDING,
            Invoice.ExtractionStatus.FAILED,
        ):
            with self.subTest(extraction_status=extraction_status):
                invoice = self.create_extraction_invoice(
                    extraction_status=extraction_status,
                )
                response = self.client.patch(
                    reverse('finance:invoice-review', args=(invoice.pk,)),
                    {'review_status': Invoice.ReviewStatus.APPROVED},
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn('review_status', response.data)
                invoice.refresh_from_db()
                self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)

    def test_reject_or_hold_before_extraction_requires_explanation(self):
        self.client.force_authenticate(user=self.finance)
        decisions = (
            (Invoice.ExtractionStatus.PENDING, Invoice.ReviewStatus.REJECTED),
            (Invoice.ExtractionStatus.FAILED, Invoice.ReviewStatus.ON_HOLD),
        )

        for extraction_status, review_status in decisions:
            with self.subTest(extraction_status=extraction_status, review_status=review_status):
                invoice = self.create_extraction_invoice(
                    extraction_status=extraction_status,
                )
                url = reverse('finance:invoice-review', args=(invoice.pk,))
                missing_notes = self.client.patch(
                    url,
                    {'review_status': review_status},
                    format='json',
                )
                self.assertEqual(
                    missing_notes.status_code,
                    status.HTTP_400_BAD_REQUEST,
                )
                self.assertIn('review_notes', missing_notes.data)

                allowed = self.client.patch(
                    url,
                    {
                        'review_status': review_status,
                        'review_notes': 'Reviewed manually because extraction was incomplete.',
                    },
                    format='json',
                )
                self.assertEqual(allowed.status_code, status.HTTP_200_OK)
                invoice.refresh_from_db()
                self.assertEqual(invoice.review_status, review_status)

    def test_review_is_blocked_while_extraction_is_processing(self):
        self.client.force_authenticate(user=self.finance)
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.PROCESSING,
        )

        for review_status in (
            Invoice.ReviewStatus.APPROVED,
            Invoice.ReviewStatus.REJECTED,
            Invoice.ReviewStatus.ON_HOLD,
        ):
            with self.subTest(review_status=review_status):
                payload = {'review_status': review_status}
                if review_status == Invoice.ReviewStatus.REJECTED:
                    payload['review_notes'] = 'Manual rejection note.'
                response = self.client.patch(
                    reverse('finance:invoice-review', args=(invoice.pk,)),
                    payload,
                    format='json',
                )

                self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        invoice.refresh_from_db()
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)
        self.assertIsNone(invoice.reviewed_by)
        self.assertIsNone(invoice.reviewed_at)

    def test_review_api_rejects_unauthenticated_and_non_finance_users(self):
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.COMPLETED,
        )
        url = reverse('finance:invoice-review', args=(invoice.pk,))

        self.client.force_authenticate(user=None)
        response = self.client.patch(
            url,
            {'review_status': Invoice.ReviewStatus.APPROVED},
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

        for user in (self.hr, self.it, self.employee):
            self.client.force_authenticate(user=user)
            with self.subTest(role=user.role):
                response = self.client.patch(
                    url,
                    {'review_status': Invoice.ReviewStatus.APPROVED},
                    format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_review_api_cannot_modify_extracted_invoice_data(self):
        self.client.force_authenticate(user=self.finance)
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.COMPLETED,
            vendor_name='Stored Vendor',
            subtotal='12.50',
            extracted_data={'vendor_name': 'Stored Vendor'},
            line_items=[{'description': 'Stored item'}],
        )

        response = self.client.patch(
            reverse('finance:invoice-review', args=(invoice.pk,)),
            {
                'review_status': Invoice.ReviewStatus.APPROVED,
                'vendor_name': 'Changed Vendor',
                'subtotal': '0.00',
                'extracted_data': {},
                'extraction_status': Invoice.ExtractionStatus.FAILED,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        invoice.refresh_from_db()
        self.assertEqual(invoice.vendor_name, 'Stored Vendor')
        self.assertEqual(str(invoice.subtotal), '12.50')
        self.assertEqual(invoice.extracted_data, {'vendor_name': 'Stored Vendor'})
        self.assertEqual(invoice.line_items, [{'description': 'Stored item'}])
        self.assertEqual(
            invoice.extraction_status,
            Invoice.ExtractionStatus.COMPLETED,
        )
        self.assertEqual(invoice.review_status, Invoice.ReviewStatus.PENDING)

    def test_omitted_optional_notes_are_preserved_on_approval(self):
        self.client.force_authenticate(user=self.finance)
        invoice = self.create_extraction_invoice(
            extraction_status=Invoice.ExtractionStatus.COMPLETED,
            review_notes='Previous review note.',
        )

        response = self.client.patch(
            reverse('finance:invoice-review', args=(invoice.pk,)),
            {'review_status': Invoice.ReviewStatus.APPROVED},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        invoice.refresh_from_db()
        self.assertEqual(invoice.review_notes, 'Previous review note.')
