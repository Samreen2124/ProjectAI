import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
import pymupdf
from docx import Document as DocxDocument
from rest_framework import status
from rest_framework.test import APITestCase

from agents.hr_agent.workflow import (
    InvalidResumeAnalysisError,
    ResumeAnalysisInputError,
    ResumeAnalysisUnavailableError,
    analyze_candidate_resume,
)
from .models import Candidate, JobDescription, resume_upload_path


class HRScreeningModelTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email='hr@example.com',
            full_name='HR User',
            password='S3cure-lantern!47-shade',
            role='HR',
        )
        self.job = JobDescription.objects.create(
            title='Software Engineer',
            department='Engineering',
            description='Build and maintain software.',
            required_skills=['Python', 'Django'],
            created_by=self.user,
        )

    def test_job_description_requires_core_fields_and_skills(self):
        job = JobDescription(required_skills=[])

        with self.assertRaises(ValidationError) as error:
            job.full_clean()

        for field in ('title', 'department', 'description', 'required_skills', 'created_by'):
            self.assertIn(field, error.exception.message_dict)

    def test_candidate_requires_job_identity_email_and_resume(self):
        candidate = Candidate()

        with self.assertRaises(ValidationError) as error:
            candidate.full_clean()

        for field in ('job', 'full_name', 'email', 'resume_file'):
            self.assertIn(field, error.exception.message_dict)

    def test_job_and_candidate_relationships_use_existing_users(self):
        candidate = Candidate.objects.create(
            job=self.job,
            full_name='Casey Candidate',
            email='casey@example.com',
            resume_file='resumes/candidate.pdf',
        )

        self.assertEqual(self.job.created_by, self.user)
        self.assertEqual(self.job.candidates.get(), candidate)
        self.assertIsNone(candidate.reviewed_by)
        self.assertIsNone(candidate.reviewed_at)

    def test_ai_analysis_does_not_change_hr_review_status(self):
        candidate = Candidate.objects.create(
            job=self.job,
            full_name='Casey Candidate',
            email='casey@example.com',
            resume_file='resumes/candidate.pdf',
            ai_analysis={'recommendation': 'REJECTED'},
        )

        self.assertEqual(candidate.review_status, Candidate.ReviewStatus.PENDING)

    def test_resume_path_uses_private_random_name_and_storage_has_no_public_url(self):
        path = resume_upload_path(None, 'Casey Candidate Resume.PDF')
        resume_storage = Candidate._meta.get_field('resume_file').storage

        self.assertRegex(path, r'^resumes/[0-9a-f]{32}\.pdf$')
        self.assertNotIn('Casey', path)
        with self.assertRaises(ValueError):
            resume_storage.url(path)


class HRScreeningAPITests(APITestCase):
    def setUp(self):
        user_model = get_user_model()
        self.hr = user_model.objects.create_user(
            email='hr@example.com',
            full_name='HR User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.HR,
        )
        self.other_hr = user_model.objects.create_user(
            email='other.hr@example.com',
            full_name='Other HR User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.HR,
        )
        self.admin = user_model.objects.create_user(
            email='admin@example.com',
            full_name='Admin User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.ADMIN,
        )
        self.finance = user_model.objects.create_user(
            email='finance@example.com',
            full_name='Finance User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.FINANCE,
        )
        self.it = user_model.objects.create_user(
            email='it@example.com',
            full_name='IT User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.IT,
        )
        self.employee = user_model.objects.create_user(
            email='employee@example.com',
            full_name='Employee User',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.EMPLOYEE,
        )
        self.job = self.create_job(self.hr)
        self.jobs_url = reverse('hr_screening:job-list')

    def tearDown(self):
        for candidate in Candidate.objects.all():
            if candidate.resume_file:
                candidate.resume_file.delete(save=False)
        super().tearDown()

    def create_job(self, created_by, **overrides):
        data = {
            'title': 'Software Engineer',
            'department': 'Engineering',
            'description': 'Build and maintain software.',
            'required_skills': ['Python', 'Django'],
            'created_by': created_by,
        }
        data.update(overrides)
        return JobDescription.objects.create(**data)

    def create_candidate(self, job, **overrides):
        data = {
            'full_name': 'Casey Candidate',
            'email': 'casey@example.com',
            'resume_file': 'resumes/candidate.pdf',
            'resume_text': 'Experienced software engineer.',
        }
        data.update(overrides)
        return Candidate.objects.create(job=job, **data)

    @staticmethod
    def pdf_content(text='Resume experience.'):
        document = pymupdf.open()
        document.new_page().insert_text((72, 72), text)
        content = document.tobytes()
        document.close()
        return content

    @staticmethod
    def docx_content(text='Resume experience.'):
        document = DocxDocument()
        document.add_paragraph(text)
        content = BytesIO()
        document.save(content)
        return content.getvalue()

    def upload(self, filename, content, *, job=None):
        job = job or self.job
        return self.client.post(
            reverse('hr_screening:candidate-upload', args=(job.pk,)),
            {
                'full_name': 'Casey Candidate',
                'email': 'casey@example.com',
                'file': SimpleUploadedFile(filename, content),
            },
            format='multipart',
        )

    def test_hr_can_create_list_retrieve_and_update_owned_jobs(self):
        self.client.force_authenticate(user=self.hr)
        response = self.client.post(
            self.jobs_url,
            {
                'title': 'Data Engineer',
                'department': 'Engineering',
                'description': 'Build data pipelines.',
                'required_skills': ['Python', 'SQL'],
                'created_by': self.other_hr.pk,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created_job = JobDescription.objects.get(pk=response.data['id'])
        self.assertEqual(created_job.created_by, self.hr)

        self.create_job(self.other_hr, title='Private HR role')
        list_response = self.client.get(self.jobs_url)
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            {item['id'] for item in list_response.data},
            {self.job.pk, created_job.pk},
        )

        detail_response = self.client.get(
            reverse('hr_screening:job-detail', args=(created_job.pk,))
        )
        update_response = self.client.patch(
            reverse('hr_screening:job-detail', args=(created_job.pk,)),
            {'title': 'Senior Data Engineer'},
            format='json',
        )
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertEqual(update_response.data['title'], 'Senior Data Engineer')

    def test_hr_cannot_access_another_hr_users_jobs_or_candidates(self):
        other_job = self.create_job(self.other_hr)
        other_candidate = self.create_candidate(other_job)
        self.client.force_authenticate(user=self.hr)

        job_response = self.client.get(
            reverse('hr_screening:job-detail', args=(other_job.pk,))
        )
        candidates_response = self.client.get(
            reverse('hr_screening:candidate-list', args=(other_job.pk,))
        )
        candidate_response = self.client.get(
            reverse('hr_screening:candidate-detail', args=(other_candidate.pk,))
        )

        self.assertEqual(job_response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(candidates_response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(candidate_response.status_code, status.HTTP_404_NOT_FOUND)

    def test_non_hr_roles_and_anonymous_users_are_denied(self):
        candidate = self.create_candidate(self.job)
        candidate_list_url = reverse(
            'hr_screening:candidate-list',
            args=(self.job.pk,),
        )
        candidate_detail_url = reverse(
            'hr_screening:candidate-detail',
            args=(candidate.pk,),
        )
        upload_url = reverse(
            'hr_screening:candidate-upload',
            args=(self.job.pk,),
        )
        self.assertEqual(
            self.client.get(self.jobs_url).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.post(upload_url, {}, format='multipart').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        for user in (self.admin, self.finance, self.it, self.employee):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                responses = (
                    self.client.get(self.jobs_url),
                    self.client.get(candidate_list_url),
                    self.client.get(candidate_detail_url),
                    self.client.post(upload_url, {}, format='multipart'),
                )
                self.assertTrue(
                    all(
                        response.status_code == status.HTTP_403_FORBIDDEN
                        for response in responses
                    )
                )

    def test_hr_can_upload_pdf_and_response_omits_private_file_path(self):
        self.client.force_authenticate(user=self.hr)

        response = self.upload('resume.pdf', self.pdf_content())

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        candidate = Candidate.objects.get(pk=response.data['id'])
        self.assertIn('Resume experience.', candidate.resume_text)
        self.assertTrue(candidate.resume_file.name.startswith('resumes/'))
        self.assertNotIn('resume_file', response.data)
        self.assertNotIn('resume_url', response.data)

    def test_hr_can_upload_docx_with_extracted_text(self):
        self.client.force_authenticate(user=self.hr)

        response = self.upload('resume.docx', self.docx_content())

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        candidate = Candidate.objects.get(pk=response.data['id'])
        self.assertEqual(candidate.resume_text, 'Resume experience.')

    def test_candidate_list_and_detail_are_scoped_and_do_not_return_file_paths(self):
        candidate = self.create_candidate(self.job)
        other_job = self.create_job(self.other_hr)
        self.create_candidate(other_job, email='other.candidate@example.com')
        self.client.force_authenticate(user=self.hr)

        list_response = self.client.get(
            reverse('hr_screening:candidate-list', args=(self.job.pk,))
        )
        detail_response = self.client.get(
            reverse('hr_screening:candidate-detail', args=(candidate.pk,))
        )

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in list_response.data], [candidate.pk])
        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.data['review_status'], 'PENDING')
        self.assertEqual(detail_response.data['resume_text'], candidate.resume_text)
        self.assertNotIn('resume_file', detail_response.data)

    def test_resume_upload_rejects_invalid_extensions_and_oversized_files(self):
        self.client.force_authenticate(user=self.hr)

        invalid_type = self.upload('resume.txt', b'Not a supported resume.')
        oversized = self.upload(
            'large.pdf',
            b'%PDF-' + b'x' * (10 * 1024 * 1024),
        )

        self.assertEqual(invalid_type.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(oversized.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Candidate.objects.count(), 0)

    def test_resume_upload_rejects_empty_and_corrupted_documents(self):
        empty_pdf = pymupdf.open()
        empty_pdf.new_page()
        empty_pdf_content = empty_pdf.tobytes()
        empty_pdf.close()
        empty_docx = DocxDocument()
        empty_docx_buffer = BytesIO()
        empty_docx.save(empty_docx_buffer)

        self.client.force_authenticate(user=self.hr)
        cases = (
            ('empty.pdf', empty_pdf_content),
            ('empty.docx', empty_docx_buffer.getvalue()),
            ('broken.pdf', b'%PDF-corrupt'),
            ('broken.docx', b'not a DOCX package'),
            ('wrong-format.pdf', self.docx_content()),
        )
        for filename, content in cases:
            with self.subTest(filename=filename):
                response = self.upload(filename, content)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.assertEqual(Candidate.objects.count(), 0)

    def test_analysis_endpoint_requires_hr_ownership(self):
        candidate = self.create_candidate(self.job)
        other_job = self.create_job(self.other_hr)
        other_candidate = self.create_candidate(
            other_job,
            email='other.candidate@example.com',
        )
        url = reverse('hr_screening:candidate-analyze', args=(candidate.pk,))
        self.assertEqual(
            self.client.post(url).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        self.client.force_authenticate(user=self.admin)
        self.assertEqual(
            self.client.post(url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self.client.force_authenticate(user=self.hr)
        other_url = reverse(
            'hr_screening:candidate-analyze',
            args=(other_candidate.pk,),
        )
        self.assertEqual(
            self.client.post(other_url).status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_analysis_endpoint_persists_ai_result_without_changing_review(self):
        candidate = self.create_candidate(self.job)
        candidate.review_status = Candidate.ReviewStatus.SHORTLISTED
        candidate.save(update_fields=('review_status',))
        response_payload = analysis_payload()
        model = Mock()
        model.invoke.return_value = SimpleNamespace(
            content=json.dumps(response_payload)
        )
        self.client.force_authenticate(user=self.hr)

        with patch(
            'agents.hr_agent.workflow.get_chat_model',
            return_value=model,
        ):
            response = self.client.post(
                reverse('hr_screening:candidate-analyze', args=(candidate.pk,))
            )

        candidate.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['ai_analysis'], response_payload)
        self.assertEqual(
            candidate.ai_analysis,
            response_payload,
        )
        self.assertEqual(
            candidate.review_status,
            Candidate.ReviewStatus.SHORTLISTED,
        )
        self.assertEqual(response.data['review_status'], 'SHORTLISTED')

    def test_analysis_endpoint_returns_safe_error_for_invalid_model_response(self):
        candidate = self.create_candidate(self.job)
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content='not valid JSON')
        self.client.force_authenticate(user=self.hr)

        with patch(
            'agents.hr_agent.workflow.get_chat_model',
            return_value=model,
        ):
            response = self.client.post(
                reverse('hr_screening:candidate-analyze', args=(candidate.pk,))
            )

        candidate.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertEqual(
            response.data,
            {'detail': 'AI returned an invalid resume analysis. Please retry.'},
        )
        self.assertEqual(candidate.ai_analysis, {})
        self.assertEqual(candidate.review_status, Candidate.ReviewStatus.PENDING)

    def test_analysis_endpoint_rejects_empty_resume_before_model_creation(self):
        candidate = self.create_candidate(self.job, resume_text='  ')
        self.client.force_authenticate(user=self.hr)

        with patch('agents.hr_agent.workflow.get_chat_model') as model:
            response = self.client.post(
                reverse('hr_screening:candidate-analyze', args=(candidate.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        model.assert_not_called()

    def test_analysis_endpoint_handles_provider_failure_without_sensitive_logs(self):
        candidate = self.create_candidate(self.job)
        model = Mock()
        model.invoke.side_effect = RuntimeError('private resume text')
        self.client.force_authenticate(user=self.hr)

        with (
            patch(
                'agents.hr_agent.workflow.get_chat_model',
                return_value=model,
            ),
            self.assertLogs('agents.hr_agent.workflow', level='ERROR') as logs,
        ):
            response = self.client.post(
                reverse('hr_screening:candidate-analyze', args=(candidate.pk,))
            )

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertNotIn('private resume text', str(logs.output))

    def test_hr_can_record_review_decisions_without_changing_ai_analysis(self):
        ai_analysis = analysis_payload()
        candidate = self.create_candidate(self.job, ai_analysis=ai_analysis)
        review_url = reverse(
            'hr_screening:candidate-review',
            args=(candidate.pk,),
        )
        self.client.force_authenticate(user=self.hr)

        for review_status in (
            Candidate.ReviewStatus.SHORTLISTED,
            Candidate.ReviewStatus.REJECTED,
            Candidate.ReviewStatus.ON_HOLD,
        ):
            with self.subTest(review_status=review_status):
                response = self.client.patch(
                    review_url,
                    {
                        'review_status': review_status,
                        'hr_notes': f'Reviewed as {review_status}.',
                    },
                    format='json',
                )

                candidate.refresh_from_db()
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(candidate.review_status, review_status)
                self.assertEqual(
                    candidate.hr_notes,
                    f'Reviewed as {review_status}.',
                )
                self.assertEqual(candidate.reviewed_by, self.hr)
                self.assertIsNotNone(candidate.reviewed_at)
                self.assertEqual(candidate.ai_analysis, ai_analysis)

    def test_review_endpoint_rejects_pending_invalid_or_missing_status(self):
        candidate = self.create_candidate(self.job)
        review_url = reverse(
            'hr_screening:candidate-review',
            args=(candidate.pk,),
        )
        self.client.force_authenticate(user=self.hr)

        for payload in (
            {'review_status': Candidate.ReviewStatus.PENDING},
            {'review_status': 'NOT_A_STATUS'},
            {'hr_notes': 'A note without a decision.'},
        ):
            with self.subTest(payload=payload):
                response = self.client.patch(
                    review_url,
                    payload,
                    format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        candidate.refresh_from_db()
        self.assertEqual(candidate.review_status, Candidate.ReviewStatus.PENDING)
        self.assertEqual(candidate.hr_notes, '')
        self.assertIsNone(candidate.reviewed_by)
        self.assertIsNone(candidate.reviewed_at)

    def test_review_notes_are_optional_and_can_be_cleared(self):
        candidate = self.create_candidate(self.job, hr_notes='Existing note.')
        review_url = reverse(
            'hr_screening:candidate-review',
            args=(candidate.pk,),
        )
        self.client.force_authenticate(user=self.hr)

        response = self.client.patch(
            review_url,
            {'review_status': Candidate.ReviewStatus.SHORTLISTED},
            format='json',
        )

        candidate.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(candidate.hr_notes, 'Existing note.')

        response = self.client.patch(
            review_url,
            {
                'review_status': Candidate.ReviewStatus.ON_HOLD,
                'hr_notes': '',
            },
            format='json',
        )

        candidate.refresh_from_db()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(candidate.hr_notes, '')

    def test_review_endpoint_returns_not_found_for_candidates_not_owned_by_hr(self):
        other_job = self.create_job(self.other_hr)
        candidate = self.create_candidate(other_job)
        self.client.force_authenticate(user=self.hr)

        response = self.client.patch(
            reverse('hr_screening:candidate-review', args=(candidate.pk,)),
            {'review_status': Candidate.ReviewStatus.REJECTED},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        candidate.refresh_from_db()
        self.assertEqual(candidate.review_status, Candidate.ReviewStatus.PENDING)
        self.assertIsNone(candidate.reviewed_by)
        self.assertIsNone(candidate.reviewed_at)

    def test_review_endpoint_denies_anonymous_and_non_hr_users(self):
        candidate = self.create_candidate(self.job)
        review_url = reverse(
            'hr_screening:candidate-review',
            args=(candidate.pk,),
        )
        payload = {'review_status': Candidate.ReviewStatus.SHORTLISTED}

        self.assertEqual(
            self.client.patch(review_url, payload, format='json').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        for user in (self.admin, self.finance, self.it, self.employee):
            with self.subTest(role=user.role):
                self.client.force_authenticate(user=user)
                response = self.client.patch(
                    review_url,
                    payload,
                    format='json',
                )
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class ResumeAnalysisWorkflowTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.hr = user_model.objects.create_user(
            email='workflow.hr@example.com',
            full_name='Workflow HR',
            password='S3cure-lantern!47-shade',
            role=user_model.Role.HR,
        )
        self.job = JobDescription.objects.create(
            title='Software Engineer',
            department='Engineering',
            description='Build and maintain Python services.',
            required_skills=['Python', 'Django'],
            minimum_experience=2,
            created_by=self.hr,
        )
        self.candidate = Candidate.objects.create(
            job=self.job,
            full_name='Private Candidate Name',
            email='private.candidate@example.com',
            resume_file='resumes/private.pdf',
            resume_text='Python developer with Django experience.',
        )

    def test_analysis_uses_shared_chat_model_and_validates_result(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(
            content=json.dumps(analysis_payload(matching_skills=['python']))
        )

        result = analyze_candidate_resume(
            self.candidate,
            self.job,
            chat_model=model,
        )

        self.assertEqual(result['match_score'], 82)
        self.assertEqual(result['matching_skills'], ['Python'])
        self.assertEqual(result['missing_required_skills'], ['Django'])
        prompt = model.invoke.call_args.args[0]
        self.assertIn(self.candidate.resume_text, prompt)
        self.assertIn(self.job.description, prompt)
        self.assertIn('Python', prompt)
        self.assertIn('"minimum_experience": "2"', prompt)
        self.assertNotIn(self.candidate.full_name, prompt)
        self.assertNotIn(self.candidate.email, prompt)

    def test_analysis_accepts_markdown_and_explanatory_text_around_json(self):
        response_json = json.dumps(analysis_payload())
        response_texts = (
            f'```json\n{response_json}\n```',
            f'Here is the analysis:\n{response_json}\nI hope this helps.',
        )

        for response_text in response_texts:
            with self.subTest(response_text=response_text[:20]):
                model = Mock()
                model.invoke.return_value = SimpleNamespace(content=response_text)

                result = analyze_candidate_resume(
                    self.candidate,
                    self.job,
                    chat_model=model,
                )

                self.assertEqual(result['match_score'], 82)

    def test_analysis_accepts_supported_langchain_list_content(self):
        response_json = json.dumps(analysis_payload())
        content_values = (
            [response_json[:80], response_json[80:]],
            [
                {'type': 'text', 'text': response_json[:80]},
                {'type': 'text', 'text': response_json[80:]},
            ],
        )

        for content in content_values:
            with self.subTest(content_type=type(content[0]).__name__):
                model = Mock()
                model.invoke.return_value = SimpleNamespace(content=content)

                result = analyze_candidate_resume(
                    self.candidate,
                    self.job,
                    chat_model=model,
                )

                self.assertEqual(result['match_score'], 82)

    def test_malformed_and_multiple_json_objects_fail_with_safe_diagnostics(self):
        response_json = json.dumps(analysis_payload())
        cases = (
            ('```json\n{not valid JSON}\n```', 'invalid_json'),
            (
                f'{response_json}\n{response_json}',
                'multiple_json_objects',
            ),
        )

        for response_text, expected_category in cases:
            with self.subTest(validation_error=expected_category):
                model = Mock()
                model.invoke.return_value = SimpleNamespace(content=response_text)

                with self.assertLogs(
                    'agents.hr_agent.workflow',
                    level='WARNING',
                ) as logs:
                    with self.assertRaises(InvalidResumeAnalysisError) as error:
                        analyze_candidate_resume(
                            self.candidate,
                            self.job,
                            chat_model=model,
                        )

                self.assertEqual(error.exception.category, expected_category)
                self.assertIn(
                    f'validation_error={expected_category}',
                    str(logs.output),
                )
                self.assertNotIn(response_text, str(logs.output))

    def test_missing_and_extra_analysis_fields_are_rejected(self):
        missing_field = analysis_payload()
        del missing_field['education']
        extra_field = analysis_payload(candidate_email='not permitted')

        for payload in (missing_field, extra_field):
            with self.subTest(fields=tuple(payload)):
                model = Mock()
                model.invoke.return_value = SimpleNamespace(
                    content=json.dumps(payload)
                )

                with self.assertRaises(InvalidResumeAnalysisError) as error:
                    analyze_candidate_resume(
                        self.candidate,
                        self.job,
                        chat_model=model,
                    )

                self.assertEqual(error.exception.category, 'schema_fields_mismatch')

    def test_empty_resume_text_fails_before_model_call(self):
        self.candidate.resume_text = '  \n'
        model = Mock()

        with self.assertRaises(ResumeAnalysisInputError):
            analyze_candidate_resume(
                self.candidate,
                self.job,
                chat_model=model,
            )

        model.invoke.assert_not_called()

    def test_invalid_score_or_skill_partition_is_rejected(self):
        invalid_payloads = (
            analysis_payload(match_score=101),
            analysis_payload(match_score=82.5),
            analysis_payload(match_score='82'),
            analysis_payload(match_score=True),
            analysis_payload(
                matching_skills=['Python'],
                missing_required_skills=[],
            ),
        )
        for payload in invalid_payloads:
            with self.subTest(payload=payload):
                model = Mock()
                model.invoke.return_value = SimpleNamespace(
                    content=json.dumps(payload)
                )
                with self.assertRaises(InvalidResumeAnalysisError):
                    analyze_candidate_resume(
                        self.candidate,
                        self.job,
                        chat_model=model,
                    )

    def test_provider_failure_does_not_log_resume_or_error_contents(self):
        model = Mock()
        model.invoke.side_effect = RuntimeError(
            'private resume text should not be logged'
        )

        with self.assertLogs('agents.hr_agent.workflow', level='ERROR') as logs:
            with self.assertRaises(ResumeAnalysisUnavailableError):
                analyze_candidate_resume(
                    self.candidate,
                    self.job,
                    chat_model=model,
                )

        self.assertNotIn('private resume text', str(logs.output))

    def test_model_setup_failure_is_converted_to_safe_error(self):
        with (
            patch(
                'agents.hr_agent.workflow.get_chat_model',
                side_effect=RuntimeError('sensitive provider details'),
            ),
            self.assertLogs('agents.hr_agent.workflow', level='ERROR') as logs,
        ):
            with self.assertRaises(ResumeAnalysisUnavailableError):
                analyze_candidate_resume(self.candidate, self.job)

        self.assertNotIn('sensitive provider details', str(logs.output))


def analysis_payload(**overrides):
    payload = {
        'candidate_summary': 'Python developer with relevant web experience.',
        'extracted_skills': ['Python', 'Django'],
        'relevant_experience': ['Built Python web services.'],
        'education': ['BSc Computer Science.'],
        'matching_skills': ['Python'],
        'missing_required_skills': ['Django'],
        'match_score': 82,
        'strengths': ['Experience building Python services.'],
        'areas_needing_hr_review': ['Confirm depth of Django experience.'],
        'match_score_explanation': 'One required skill is not sufficiently evidenced.',
    }
    payload.update(overrides)
    return payload
