import logging

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_services.api_errors import dependency_unavailable_response
from apps.accounts.models import User
from apps.accounts.permissions import IsAdminRole, IsITRole
from document_processing import DocumentProcessingError, process_uploaded_document

from agents.it_helpdesk_agent.constants import IT_HELPDESK_AGENT_TYPE

from .models import SupportTicket
from .permissions import CanListCreateTickets, CanReadTickets
from .serializers import (
    SupportTicketSerializer,
    TicketAssignmentSerializer,
    TicketResolutionSerializer,
    TicketStatusSerializer,
)


logger = logging.getLogger(__name__)


def _accessible_tickets(user):
    tickets = SupportTicket.objects.select_related('requester', 'assigned_to')
    if user.role in (User.Role.IT, User.Role.ADMIN):
        return tickets
    return tickets.filter(requester=user)


class SupportTicketListCreateView(generics.ListCreateAPIView):
    serializer_class = SupportTicketSerializer
    permission_classes = (IsAuthenticated, CanListCreateTickets)

    def get_queryset(self):
        return _accessible_tickets(self.request.user)

    def perform_create(self, serializer):
        serializer.save(requester=self.request.user)


class SupportTicketDetailView(generics.RetrieveAPIView):
    serializer_class = SupportTicketSerializer
    permission_classes = (IsAuthenticated, CanReadTickets)

    def get_queryset(self):
        return _accessible_tickets(self.request.user)


class TicketStatusUpdateView(APIView):
    permission_classes = (IsAuthenticated, IsITRole)

    def patch(self, request, pk):
        ticket = get_object_or_404(
            SupportTicket.objects.select_related('requester', 'assigned_to'),
            pk=pk,
        )
        serializer = TicketStatusSerializer(
            data=request.data,
            context={'ticket': ticket},
        )
        serializer.is_valid(raise_exception=True)
        ticket.status = serializer.validated_data['status']
        if ticket.status == SupportTicket.Status.RESOLVED:
            ticket.resolved_at = timezone.now()
        elif ticket.status != SupportTicket.Status.CLOSED:
            ticket.resolved_at = None
        ticket.save(update_fields=('status', 'resolved_at', 'updated_at'))
        return Response(SupportTicketSerializer(ticket).data)


class TicketAssignmentView(APIView):
    permission_classes = (IsAuthenticated, IsITRole)

    def patch(self, request, pk):
        ticket = get_object_or_404(
            SupportTicket.objects.select_related('requester', 'assigned_to'),
            pk=pk,
        )
        serializer = TicketAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket.assigned_to = serializer.validated_data['assigned_to']
        ticket.save(update_fields=('assigned_to', 'updated_at'))
        return Response(SupportTicketSerializer(ticket).data)


class TicketResolutionView(APIView):
    permission_classes = (IsAuthenticated, IsITRole)

    def patch(self, request, pk):
        ticket = get_object_or_404(
            SupportTicket.objects.select_related('requester', 'assigned_to'),
            pk=pk,
        )
        serializer = TicketResolutionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ticket.resolution = serializer.validated_data['resolution']
        ticket.status = SupportTicket.Status.RESOLVED
        ticket.resolved_at = timezone.now()
        ticket.save(
            update_fields=('resolution', 'status', 'resolved_at', 'updated_at')
        )
        return Response(SupportTicketSerializer(ticket).data)


class TicketAIAnalysisView(APIView):
    permission_classes = (IsAuthenticated, CanReadTickets)

    def post(self, request, pk):
        ticket = get_object_or_404(_accessible_tickets(request.user), pk=pk)
        try:
            from agents.it_helpdesk_agent.workflow import (
                HelpdeskAnalysisError,
                analyze_support_ticket,
            )

            result = analyze_support_ticket(ticket)
        except ImportError as error:
            return dependency_unavailable_response('it_helpdesk_analysis', error)
        except HelpdeskAnalysisError as error:
            logger.warning(
                'Helpdesk AI analysis failed '
                '(stage=%s reason_code=%s exception_type=%s)',
                error.stage,
                error.reason_code,
                type(error).__name__,
            )
            return Response(
                {'detail': str(error)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        updated_ticket = _accessible_tickets(request.user).get(pk=ticket.pk)
        return Response(
            {
                'ticket': SupportTicketSerializer(updated_ticket).data,
                'analysis': result['analysis'],
            }
        )


class KnowledgeDocumentUploadView(APIView):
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
        source = f'it_helpdesk_documents/{document_name}'
        try:
            chunks = process_uploaded_document(
                uploaded_file,
                filename=document_name,
                source=source,
                metadata={'agent_type': IT_HELPDESK_AGENT_TYPE},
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
                agent_type=IT_HELPDESK_AGENT_TYPE,
            )
        except ImportError as error:
            return dependency_unavailable_response('it_helpdesk_knowledge_base', error)
        except Exception as error:
            logger.error(
                'Helpdesk document indexing failed (exception_type=%s)',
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


class KnowledgeDocumentListView(APIView):
    permission_classes = (IsAuthenticated, IsAdminRole)

    def get(self, request):
        try:
            from ai_services.vector_store import ChromaVectorStore

            stored_documents = ChromaVectorStore().collection.get(
                where={'agent_type': IT_HELPDESK_AGENT_TYPE},
                include=['metadatas'],
            )
        except ImportError as error:
            return dependency_unavailable_response('it_helpdesk_knowledge_base', error)
        except Exception as error:
            logger.error(
                'Helpdesk document listing failed (exception_type=%s)',
                type(error).__name__,
            )
            return Response(
                {'detail': 'Document listing failed. Please try again later.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        documents_by_source = {}
        for metadata in stored_documents.get('metadatas') or []:
            if (
                not isinstance(metadata, dict)
                or metadata.get('agent_type') != IT_HELPDESK_AGENT_TYPE
            ):
                continue
            source = metadata.get('source')
            document_name = metadata.get('document_name')
            if (
                not isinstance(source, str)
                or not source.strip()
                or not isinstance(document_name, str)
                or not document_name.strip()
            ):
                continue
            documents_by_source[source] = {
                'document_name': document_name,
                'source': source,
            }

        documents = sorted(
            documents_by_source.values(),
            key=lambda document: (
                document['document_name'].casefold(),
                document['source'].casefold(),
            ),
        )
        return Response({'documents': documents})
