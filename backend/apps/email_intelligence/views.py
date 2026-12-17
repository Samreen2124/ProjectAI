import logging

from rest_framework import generics, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_services.api_errors import dependency_unavailable_response
from apps.accounts.models import User
from apps.accounts.permissions import IsAdminRole
from document_processing import DocumentProcessingError, process_uploaded_document

from .models import EmailRecord
from .permissions import IsEmailRecordOwnerOrAdmin
from .serializers import EmailRecordListSerializer, EmailRecordSerializer


logger = logging.getLogger(__name__)


class EmailListCreateView(generics.ListCreateAPIView):
    permission_classes = (IsAuthenticated,)

    def get_queryset(self):
        queryset = EmailRecord.objects.select_related('submitted_by')
        if self.request.user.role != User.Role.ADMIN:
            queryset = queryset.filter(submitted_by=self.request.user)
        return queryset

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return EmailRecordSerializer
        return EmailRecordListSerializer

    def perform_create(self, serializer):
        serializer.save(submitted_by=self.request.user)


class EmailDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, IsEmailRecordOwnerOrAdmin)
    serializer_class = EmailRecordSerializer

    def get_queryset(self):
        queryset = EmailRecord.objects.select_related('submitted_by').prefetch_related(
            'actions__performed_by'
        )
        if self.request.user.role != User.Role.ADMIN:
            queryset = queryset.filter(submitted_by=self.request.user)
        return queryset


class EmailProcessView(generics.GenericAPIView):
    permission_classes = (IsAuthenticated, IsEmailRecordOwnerOrAdmin)
    serializer_class = EmailRecordSerializer

    def get_queryset(self):
        queryset = EmailRecord.objects.select_related('submitted_by').prefetch_related(
            'actions__performed_by'
        )
        if self.request.user.role != User.Role.ADMIN:
            queryset = queryset.filter(submitted_by=self.request.user)
        return queryset

    def post(self, request, *args, **kwargs):
        email = self.get_object()
        try:
            from agents.email_agent.workflow import (
                EmailAlreadyProcessing,
                EmailProcessingError,
                process_email_record,
            )
        except ImportError as error:
            return dependency_unavailable_response('email', error)

        try:
            processed_email = process_email_record(
                email.pk,
                requested_by=request.user,
            )
        except ImportError as error:
            return dependency_unavailable_response('email', error)
        except EmailAlreadyProcessing as error:
            return Response(
                {'detail': str(error)},
                status=status.HTTP_409_CONFLICT,
            )
        except EmailProcessingError as error:
            return Response(
                {'detail': str(error)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        processed_email = self.get_queryset().get(pk=processed_email.pk)
        return Response(self.get_serializer(processed_email).data)


class DocumentUploadView(APIView):
    permission_classes = (IsAuthenticated, IsAdminRole)
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        uploaded_file = request.FILES.get('file')
        if uploaded_file is None:
            return Response(
                {'detail': 'A document file is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        document_name = uploaded_file.name
        source = f'company_documents/{document_name}'
        try:
            chunks = process_uploaded_document(
                uploaded_file,
                filename=document_name,
                source=source,
                metadata={'agent_type': 'email'},
            )
        except DocumentProcessingError as error:
            return Response(
                {'detail': str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not chunks:
            return Response(
                {'detail': 'The document contains no extractable text.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            from ai_services.vector_store import ChromaVectorStore

            indexed_chunks = ChromaVectorStore().add_documents(
                chunks,
                agent_type='email',
            )
        except ImportError as error:
            return dependency_unavailable_response('email_knowledge_base', error)
        except Exception as error:
            logger.error(
                'Document indexing failed (exception_type=%s)',
                type(error).__name__,
            )
            return Response(
                {'detail': 'Document indexing failed. Please try again later.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(
            {
                'document_name': document_name,
                'indexed_chunks': indexed_chunks,
            },
            status=status.HTTP_201_CREATED,
        )
