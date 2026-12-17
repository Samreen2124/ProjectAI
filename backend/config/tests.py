import builtins
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.email_intelligence.models import EmailRecord
from apps.finance.models import Invoice
from apps.hr_screening.models import Candidate, JobDescription
from apps.it_helpdesk.models import SupportTicket


User = get_user_model()


class AgentRouteImportTests(SimpleTestCase):
    def test_agent_routes_resolve_without_importing_ai_dependencies(self):
        script = """
import os
import sys

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from django.urls import reverse

routes = (
    ('email_agent:email-list', ()),
    ('email_agent:email-process', (1,)),
    ('hr_screening:job-list', ()),
    ('hr_screening:candidate-analyze', (1,)),
    ('finance:invoice-list', ()),
    ('finance:invoice-extract', (1,)),
    ('it_helpdesk:ticket-list', ()),
    ('it_helpdesk:ticket-analyze', (1,)),
)
for route_name, args in routes:
    assert reverse(route_name, args=args).startswith('/api/')

heavyweight_modules = (
    'chromadb',
    'google.genai',
    'langchain_google_genai',
    'langgraph',
    'langsmith',
    'xxhash',
)
loaded = [
    module_name for module_name in heavyweight_modules
    if module_name in sys.modules
]
if loaded:
    raise AssertionError(f'AI dependencies imported during route loading: {loaded}')
"""
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=Path(__file__).resolve().parents[1],
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            result.returncode,
            0,
            f'{result.stdout}\n{result.stderr}',
        )


class AgentDependencyUnavailableAPITests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email='employee@example.com',
            full_name='Employee Example',
            password='A-strong-example!Password-42',
        )

    def test_authenticated_profile_and_email_list_remain_available(self):
        self.client.force_authenticate(user=self.user)

        profile_response = self.client.get(reverse('accounts:profile'))
        email_list_response = self.client.get(reverse('email_agent:email-list'))

        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)
        self.assertEqual(email_list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(email_list_response.data, [])

    def test_authenticated_profile_and_email_list_remain_available(self):
        self.client.force_authenticate(user=self.user)

        profile_response = self.client.get(reverse('accounts:profile'))
        email_list_response = self.client.get(reverse('email_agent:email-list'))

        self.assertEqual(profile_response.status_code, status.HTTP_200_OK)
        self.assertEqual(email_list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(email_list_response.data, [])

    def assert_ai_dependency_unavailable(self, module_name, request):
        original_import = builtins.__import__

        def block_workflow_import(name, *args, **kwargs):
            if name == module_name:
                raise ImportError('simulated blocked native dependency')
            return original_import(name, *args, **kwargs)

        with (
            self.assertLogs('ai_services.api_errors', level='ERROR') as logs,
            patch('builtins.__import__', side_effect=block_workflow_import),
        ):
            response = request()

        self.assertEqual(
            response.status_code,
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
        self.assertEqual(
            response.data,
            {
                'code': 'AI_DEPENDENCY_UNAVAILABLE',
                'detail': (
                    'AI processing is unavailable in this environment. '
                    'Contact an administrator.'
                ),
            },
        )
        self.assertIn('exception_type=ImportError', '\n'.join(logs.output))
        self.assertNotIn('simulated blocked native dependency', str(response.data))

    def test_email_processing_reports_dependency_unavailable(self):
        email = EmailRecord.objects.create(
            submitted_by=self.user,
            sender_email='customer@example.com',
            subject='Order question',
            body='Where is my order?',
        )
        self.client.force_authenticate(user=self.user)

        self.assert_ai_dependency_unavailable(
            'agents.email_agent.workflow',
            lambda: self.client.post(
                reverse('email_agent:email-process', args=(email.pk,)),
                {},
                format='json',
            ),
        )

    def test_hr_analysis_reports_dependency_unavailable(self):
        hr_user = User.objects.create_user(
            email='hr@example.com',
            full_name='HR Example',
            password='A-strong-example!Password-42',
            role=User.Role.HR,
        )
        job = JobDescription.objects.create(
            title='Engineer',
            department='Engineering',
            description='Build software.',
            required_skills=['Python'],
            created_by=hr_user,
        )
        candidate = Candidate.objects.create(
            job=job,
            full_name='Candidate Example',
            email='candidate@example.com',
            resume_file='resumes/candidate.pdf',
            resume_text='Python engineer.',
        )
        self.client.force_authenticate(user=hr_user)

        self.assert_ai_dependency_unavailable(
            'agents.hr_agent.workflow',
            lambda: self.client.post(
                reverse('hr_screening:candidate-analyze', args=(candidate.pk,)),
                {},
                format='json',
            ),
        )

    def test_finance_extraction_reports_dependency_unavailable(self):
        finance_user = User.objects.create_user(
            email='finance@example.com',
            full_name='Finance Example',
            password='A-strong-example!Password-42',
            role=User.Role.FINANCE,
        )
        invoice = Invoice.objects.create(
            uploaded_by=finance_user,
            invoice_file='invoices/example.pdf',
            original_filename='example.pdf',
            extracted_text='Invoice total: 100.00',
        )
        self.client.force_authenticate(user=finance_user)

        self.assert_ai_dependency_unavailable(
            'agents.finance_agent.workflow',
            lambda: self.client.post(
                reverse('finance:invoice-extract', args=(invoice.pk,)),
                {},
                format='json',
            ),
        )
        invoice.refresh_from_db()
        self.assertEqual(invoice.extraction_status, Invoice.ExtractionStatus.FAILED)
        self.assertIsNone(invoice.processing_token)

    def test_helpdesk_analysis_reports_dependency_unavailable(self):
        ticket = SupportTicket.objects.create(
            requester=self.user,
            subject='Laptop cannot connect',
            description='The laptop cannot connect to the office network.',
            category=SupportTicket.Category.NETWORK,
            priority=SupportTicket.Priority.HIGH,
        )
        self.client.force_authenticate(user=self.user)

        self.assert_ai_dependency_unavailable(
            'agents.it_helpdesk_agent.workflow',
            lambda: self.client.post(
                reverse('it_helpdesk:ticket-analyze', args=(ticket.pk,)),
                {},
                format='json',
            ),
        )


class AgentRoleVisibilityAPITests(APITestCase):
    def setUp(self):
        self.users = {
            role: User.objects.create_user(
                email=f'{role.lower()}-agent@example.com',
                full_name=f'{role.title()} Agent User',
                password='A-strong-example!Password-42',
                role=role,
            )
            for role in User.Role.values
        }

    def get_as_role(self, role, url_name):
        self.client.force_authenticate(user=self.users[role])
        return self.client.get(reverse(url_name))

    def test_hr_agent_api_is_limited_to_hr_role(self):
        self.assertEqual(
            self.get_as_role(User.Role.HR, 'hr_screening:job-list').status_code,
            status.HTTP_200_OK,
        )
        for role in User.Role.values:
            if role == User.Role.HR:
                continue
            with self.subTest(role=role):
                self.assertEqual(
                    self.get_as_role(role, 'hr_screening:job-list').status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_finance_agent_api_is_limited_to_finance_and_admin_roles(self):
        for role in (User.Role.ADMIN, User.Role.FINANCE):
            with self.subTest(role=role):
                self.assertEqual(
                    self.get_as_role(role, 'finance:invoice-list').status_code,
                    status.HTTP_200_OK,
                )

        for role in User.Role.values:
            if role in (User.Role.ADMIN, User.Role.FINANCE):
                continue
            with self.subTest(role=role):
                self.assertEqual(
                    self.get_as_role(role, 'finance:invoice-list').status_code,
                    status.HTTP_403_FORBIDDEN,
                )

    def test_email_and_helpdesk_lists_are_available_to_authenticated_roles(self):
        for role in User.Role.values:
            with self.subTest(role=role, agent='email'):
                self.assertEqual(
                    self.get_as_role(role, 'email_agent:email-list').status_code,
                    status.HTTP_200_OK,
                )
            with self.subTest(role=role, agent='helpdesk'):
                self.assertEqual(
                    self.get_as_role(role, 'it_helpdesk:ticket-list').status_code,
                    status.HTTP_200_OK,
                )
