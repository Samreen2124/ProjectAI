import logging
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from django.db import DatabaseError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers, status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ai_services.api_errors import dependency_unavailable_response
from document_processing import DocumentProcessingError, process_resume_document

from .models import Invoice
from .permissions import IsAdminOrFinanceRole
from .serializers import (
    InvoiceDetailSerializer,
    InvoiceListQuerySerializer,
    InvoiceReviewSerializer,
    InvoiceSerializer,
    InvoiceUploadSerializer,
)


logger = logging.getLogger(__name__)

FINANCE_EXTRACTION_STALE_AFTER = timedelta(minutes=5)


def _is_stale_extraction_claim(invoice, now):
    return (
        invoice.processing_started_at is None
        or invoice.processing_started_at < now - FINANCE_EXTRACTION_STALE_AFTER
    )


def _recover_stale_invoice_extractions(queryset=None, now=None):
    now = now or timezone.now()
    queryset = queryset if queryset is not None else Invoice.objects.all()
    return queryset.filter(
        extraction_status=Invoice.ExtractionStatus.PROCESSING,
    ).filter(
        Q(processing_started_at__isnull=True)
        | Q(processing_started_at__lt=now - FINANCE_EXTRACTION_STALE_AFTER)
    ).update(
        extraction_status=Invoice.ExtractionStatus.FAILED,
        processing_token=None,
        processing_started_at=None,
        updated_at=now,
    )


def _owns_extraction_claim(invoice, processing_token):
    return (
        invoice is not None
        and invoice.extraction_status == Invoice.ExtractionStatus.PROCESSING
        and invoice.processing_token == processing_token
    )


def _finish_extraction_failure(invoice_id, processing_token):
    with transaction.atomic():
        invoice = (
            Invoice.objects.select_for_update()
            .filter(pk=invoice_id)
            .first()
        )
        if not _owns_extraction_claim(invoice, processing_token):
            return False

        invoice.extraction_status = Invoice.ExtractionStatus.FAILED
        invoice.processing_token = None
        invoice.processing_started_at = None
        invoice.save(
            update_fields=(
                'extraction_status',
                'processing_token',
                'processing_started_at',
                'updated_at',
            )
        )
    return True


def _finish_extraction_success(invoice_id, processing_token, result):
    with transaction.atomic():
        invoice = (
            Invoice.objects.select_for_update()
            .filter(pk=invoice_id)
            .first()
        )
        if not _owns_extraction_claim(invoice, processing_token):
            return None

        for field, value in result['invoice_fields'].items():
            setattr(invoice, field, value)
        invoice.extracted_data = result['extracted_data']
        invoice.extraction_status = Invoice.ExtractionStatus.COMPLETED
        invoice.processing_token = None
        invoice.processing_started_at = None
        invoice.save(
            update_fields=(
                *result['invoice_fields'],
                'extracted_data',
                'extraction_status',
                'processing_token',
                'processing_started_at',
                'updated_at',
            )
        )
    return invoice


class InvoiceUploadView(APIView):
    permission_classes = (IsAuthenticated, IsAdminOrFinanceRole)
    parser_classes = (MultiPartParser, FormParser)

    def post(self, request):
        serializer = InvoiceUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uploaded_file = serializer.validated_data['file']

        try:
            extracted_text = process_resume_document(
                uploaded_file,
                filename=uploaded_file.name,
            )
        except DocumentProcessingError as error:
            raise serializers.ValidationError(
                {
                    'file': [
                        'Upload a valid PDF or DOCX invoice containing extractable text.'
                    ]
                }
            ) from error

        original_filename = Path(uploaded_file.name).name[:255]
        invoice = Invoice(
            uploaded_by=request.user,
            original_filename=original_filename,
            extracted_text=extracted_text,
            extraction_status=Invoice.ExtractionStatus.PENDING,
        )
        try:
            uploaded_file.seek(0)
            with transaction.atomic():
                invoice.invoice_file.save(
                    original_filename,
                    uploaded_file,
                    save=False,
                )
                invoice.save()
        except (DatabaseError, OSError) as error:
            if invoice.invoice_file.name:
                try:
                    invoice.invoice_file.storage.delete(invoice.invoice_file.name)
                except OSError as cleanup_error:
                    logger.error(
                        'Invoice upload cleanup failed: exception_type=%s',
                        type(cleanup_error).__name__,
                    )
            logger.error(
                'Invoice upload failed: exception_type=%s',
                type(error).__name__,
            )
            return Response(
                {'detail': 'Invoice could not be saved. Please try again later.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            InvoiceDetailSerializer(invoice).data,
            status=status.HTTP_201_CREATED,
        )


class InvoiceListView(generics.ListAPIView):
    permission_classes = (IsAuthenticated, IsAdminOrFinanceRole)
    serializer_class = InvoiceSerializer

    def get_queryset(self):
        _recover_stale_invoice_extractions()
        query_serializer = InvoiceListQuerySerializer(
            data=self.request.query_params,
        )
        query_serializer.is_valid(raise_exception=True)
        queryset = Invoice.objects.select_related('uploaded_by', 'reviewed_by')
        return queryset.filter(**query_serializer.validated_data).order_by(
            '-created_at',
            '-pk',
        )


class InvoiceDetailView(generics.RetrieveAPIView):
    permission_classes = (IsAuthenticated, IsAdminOrFinanceRole)
    serializer_class = InvoiceDetailSerializer
    queryset = Invoice.objects.select_related('uploaded_by', 'reviewed_by')

    def get_object(self):
        invoice = super().get_object()
        _recover_stale_invoice_extractions(
            Invoice.objects.filter(pk=invoice.pk),
        )
        invoice.refresh_from_db()
        return invoice


class InvoiceExtractionView(APIView):
    permission_classes = (IsAuthenticated, IsAdminOrFinanceRole)

    def post(self, request, pk):
        with transaction.atomic():
            invoice = get_object_or_404(
                Invoice.objects.select_for_update(),
                pk=pk,
            )
            if invoice.review_status == Invoice.ReviewStatus.APPROVED:
                return Response(
                    {'detail': 'Approved invoices cannot be re-extracted.'},
                    status=status.HTTP_409_CONFLICT,
                )
            if invoice.extraction_status == Invoice.ExtractionStatus.PROCESSING:
                now = timezone.now()
                if _is_stale_extraction_claim(invoice, now):
                    invoice.extraction_status = Invoice.ExtractionStatus.FAILED
                    invoice.processing_token = None
                    invoice.processing_started_at = None
                    invoice.save(
                        update_fields=(
                            'extraction_status',
                            'processing_token',
                            'processing_started_at',
                            'updated_at',
                        )
                    )
                else:
                    return Response(
                        {'detail': 'Invoice extraction is already in progress.'},
                        status=status.HTTP_409_CONFLICT,
                    )
            if not invoice.extracted_text.strip():
                invoice.extraction_status = Invoice.ExtractionStatus.FAILED
                invoice.processing_token = None
                invoice.processing_started_at = None
                invoice.save(
                    update_fields=(
                        'extraction_status',
                        'processing_token',
                        'processing_started_at',
                        'updated_at',
                    )
                )
                return Response(
                    {'detail': 'Invoice text is unavailable for extraction.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            processing_token = uuid4()
            now = timezone.now()
            invoice.extraction_status = Invoice.ExtractionStatus.PROCESSING
            invoice.processing_token = processing_token
            invoice.processing_started_at = now
            invoice.save(
                update_fields=(
                    'extraction_status',
                    'processing_token',
                    'processing_started_at',
                    'updated_at',
                )
            )

        try:
            from agents.finance_agent.workflow import (
                InvalidInvoiceExtractionError,
                InvoiceExtractionInputError,
                InvoiceExtractionUnavailableError,
                extract_invoice_information,
            )

            result = extract_invoice_information(invoice)
        except ImportError as error:
            _finish_extraction_failure(invoice.pk, processing_token)
            return dependency_unavailable_response('finance_invoice_extraction', error)
        except InvoiceExtractionInputError:
            _finish_extraction_failure(invoice.pk, processing_token)
            return Response(
                {'detail': 'Invoice text is unavailable for extraction.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except InvalidInvoiceExtractionError as error:
            logger.warning(
                'Invoice extraction response validation failed: '
                'validation_field=%s validation_error=%s',
                error.field,
                error.category,
            )
            _finish_extraction_failure(invoice.pk, processing_token)
            return Response(
                {'detail': 'Invoice extraction returned invalid data. Please retry.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except InvoiceExtractionUnavailableError:
            _finish_extraction_failure(invoice.pk, processing_token)
            return Response(
                {'detail': 'Invoice extraction is temporarily unavailable.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        except Exception as error:
            logger.error(
                'Invoice extraction failed unexpectedly: exception_type=%s',
                type(error).__name__,
            )
            _finish_extraction_failure(invoice.pk, processing_token)
            return Response(
                {'detail': 'Invoice extraction is temporarily unavailable.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        invoice = _finish_extraction_success(invoice.pk, processing_token, result)
        if invoice is None:
            return Response(
                {'detail': 'Invoice extraction ownership was superseded.'},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            InvoiceDetailSerializer(invoice).data,
            status=status.HTTP_200_OK,
        )


class InvoiceReviewView(APIView):
    permission_classes = (IsAuthenticated, IsAdminOrFinanceRole)

    def patch(self, request, pk):
        with transaction.atomic():
            invoice = get_object_or_404(
                Invoice.objects.select_for_update(),
                pk=pk,
            )
            if invoice.extraction_status == Invoice.ExtractionStatus.PROCESSING:
                return Response(
                    {'detail': 'Invoice cannot be reviewed while extraction is in progress.'},
                    status=status.HTTP_409_CONFLICT,
                )

            serializer = InvoiceReviewSerializer(
                invoice,
                data=request.data,
            )
            serializer.is_valid(raise_exception=True)
            validated_data = serializer.validated_data
            invoice.review_status = validated_data['review_status']
            if 'review_notes' in validated_data:
                invoice.review_notes = validated_data['review_notes']
            invoice.reviewed_by = request.user
            invoice.reviewed_at = timezone.now()
            invoice.save(
                update_fields=(
                    'review_status',
                    'review_notes',
                    'reviewed_by',
                    'reviewed_at',
                    'updated_at',
                )
            )

        return Response(
            InvoiceDetailSerializer(invoice).data,
            status=status.HTTP_200_OK,
        )
