from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from .storage import PrivateInvoiceStorage


def invoice_upload_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in {'.pdf', '.docx'}:
        suffix = '.bin'
    return f'invoices/{uuid4().hex}{suffix}'


class Invoice(models.Model):
    class ExtractionStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PROCESSING = 'PROCESSING', 'Processing'
        COMPLETED = 'COMPLETED', 'Completed'
        FAILED = 'FAILED', 'Failed'

    class ReviewStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        ON_HOLD = 'ON_HOLD', 'On hold'

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='uploaded_invoices',
    )
    invoice_file = models.FileField(
        upload_to=invoice_upload_path,
        storage=PrivateInvoiceStorage(),
        validators=[
            FileExtensionValidator(allowed_extensions=('pdf', 'docx')),
        ],
        max_length=255,
    )
    original_filename = models.CharField(max_length=255)
    extracted_text = models.TextField(blank=True)
    vendor_name = models.CharField(max_length=255, blank=True)
    vendor_gstin = models.CharField(max_length=15, blank=True)
    invoice_number = models.CharField(max_length=100, blank=True)
    invoice_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    purchase_order_number = models.CharField(max_length=100, blank=True)
    currency = models.CharField(max_length=3, blank=True, default='')
    subtotal = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    tax_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    total_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    line_items = models.JSONField(default=list, blank=True)
    extracted_data = models.JSONField(default=dict, blank=True)
    extraction_status = models.CharField(
        max_length=16,
        choices=ExtractionStatus.choices,
        default=ExtractionStatus.PENDING,
    )
    processing_token = models.UUIDField(null=True, blank=True, editable=False)
    processing_started_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
    )
    review_status = models.CharField(
        max_length=16,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
    )
    review_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='reviewed_invoices',
        null=True,
        blank=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(
                fields=('uploaded_by', '-created_at'),
                name='finance_upload_created_idx',
            ),
            models.Index(
                fields=('review_status', '-created_at'),
                name='finance_review_created_idx',
            ),
            models.Index(
                fields=('extraction_status', '-created_at'),
                name='finance_extract_created_idx',
            ),
            models.Index(
                fields=('vendor_gstin', 'invoice_number'),
                name='finance_vendor_invoice_idx',
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(subtotal__gte=0) | Q(subtotal__isnull=True),
                name='finance_subtotal_nonnegative',
            ),
            models.CheckConstraint(
                condition=Q(tax_amount__gte=0) | Q(tax_amount__isnull=True),
                name='finance_tax_nonnegative',
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0) | Q(total_amount__isnull=True),
                name='finance_total_nonnegative',
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        review_status='PENDING',
                        reviewed_by__isnull=True,
                        reviewed_at__isnull=True,
                    )
                    | Q(
                        review_status__in=('APPROVED', 'REJECTED', 'ON_HOLD'),
                        reviewed_by__isnull=False,
                        reviewed_at__isnull=False,
                    )
                ),
                name='finance_review_audit_consistent',
            ),
        ]

    def __str__(self):
        return self.invoice_number or self.original_filename
