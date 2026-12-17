import logging

from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_services.api_errors import dependency_unavailable_response
from apps.accounts.permissions import IsHRRole
from document_processing import DocumentProcessingError, process_resume_document

from .models import Candidate, JobDescription
from .serializers import (
    CandidateDetailSerializer,
    CandidateListSerializer,
    CandidateReviewSerializer,
    JobDescriptionSerializer,
    ResumeUploadSerializer,
)


logger = logging.getLogger(__name__)


class JobDescriptionListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated, IsHRRole)
    serializer_class = JobDescriptionSerializer

    def get_queryset(self):
        return JobDescription.objects.filter(
            created_by=self.request.user
        ).select_related('created_by')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class JobDescriptionDetailView(generics.RetrieveUpdateAPIView):
    permission_classes = (IsAuthenticated, IsHRRole)
    serializer_class = JobDescriptionSerializer

    def get_queryset(self):
        return JobDescription.objects.filter(
            created_by=self.request.user
        ).select_related('created_by')


class CandidateListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, IsHRRole)
    serializer_class = CandidateListSerializer

    def get_queryset(self):
        job = get_object_or_404(
            JobDescription.objects.filter(created_by=self.request.user),
            pk=self.kwargs['job_pk'],
        )
        return job.candidates.select_related('job', 'reviewed_by')


class CandidateDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, IsHRRole)
    serializer_class = CandidateDetailSerializer
    queryset = Candidate.objects.select_related('job', 'reviewed_by')

    def get_queryset(self):
        return super().get_queryset().filter(job__created_by=self.request.user)


class CandidateAnalysisView(APIView):
    permission_classes = (IsAuthenticated, IsHRRole)

    def post(self, request, pk):
        candidate = get_object_or_404(
            Candidate.objects.select_related('job').filter(
                job__created_by=request.user,
            ),
            pk=pk,
        )
        try:
            from agents.hr_agent.workflow import (
                InvalidResumeAnalysisError,
                ResumeAnalysisInputError,
                ResumeAnalysisUnavailableError,
                analyze_candidate_resume,
            )

            analysis = analyze_candidate_resume(candidate, candidate.job)
        except ImportError as error:
            return dependency_unavailable_response('hr_resume_analysis', error)
        except ResumeAnalysisInputError as error:
            return Response(
                {'detail': str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except InvalidResumeAnalysisError:
            return Response(
                {'detail': 'AI returned an invalid resume analysis. Please retry.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except ResumeAnalysisUnavailableError:
            return Response(
                {'detail': 'Resume analysis is temporarily unavailable.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        candidate.ai_analysis = analysis
        candidate.save(update_fields=('ai_analysis', 'updated_at'))
        return Response(
            {
                'candidate_id': candidate.pk,
                'ai_analysis': analysis,
                'review_status': candidate.review_status,
            },
            status=status.HTTP_200_OK,
        )


class CandidateReviewView(APIView):
    permission_classes = (IsAuthenticated, IsHRRole)

    def patch(self, request, pk):
        candidate = get_object_or_404(
            Candidate.objects.select_related('job', 'reviewed_by').filter(
                job__created_by=request.user,
            ),
            pk=pk,
        )
        serializer = CandidateReviewSerializer(
            candidate,
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)
        candidate = serializer.save(
            reviewed_by=request.user,
            reviewed_at=timezone.now(),
        )
        return Response(
            CandidateDetailSerializer(candidate).data,
            status=status.HTTP_200_OK,
        )


class ResumeUploadView(APIView):
    permission_classes = (IsAuthenticated, IsHRRole)
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request, job_pk):
        job = get_object_or_404(
            JobDescription.objects.filter(
                created_by=request.user,
                is_active=True,
            ),
            pk=job_pk,
        )
        serializer = ResumeUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploaded_file = serializer.validated_data['file']

        try:
            resume_text = process_resume_document(
                uploaded_file,
                filename=uploaded_file.name,
            )
        except DocumentProcessingError as error:
            raise serializers.ValidationError({'file': str(error)}) from error

        candidate = Candidate(
            job=job,
            full_name=serializer.validated_data['full_name'],
            email=serializer.validated_data['email'],
            resume_text=resume_text,
        )
        try:
            uploaded_file.seek(0)
            with transaction.atomic():
                candidate.resume_file.save(
                    uploaded_file.name,
                    uploaded_file,
                    save=False,
                )
                candidate.save()
        except (DatabaseError, OSError) as error:
            if candidate.resume_file.name:
                try:
                    candidate.resume_file.storage.delete(candidate.resume_file.name)
                except OSError as cleanup_error:
                    logger.error(
                        'Resume upload cleanup failed: exception_type=%s',
                        type(cleanup_error).__name__,
                    )
            logger.error(
                'Resume upload failed: exception_type=%s',
                type(error).__name__,
            )
            return Response(
                {'detail': 'Resume could not be saved. Please try again later.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            CandidateDetailSerializer(candidate).data,
            status=status.HTTP_201_CREATED,
        )
