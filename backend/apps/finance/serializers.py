from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from document_processing import MAX_DOCUMENT_SIZE_BYTES

from .models import Invoice


class InvoiceUploadSerializer(serializers.Serializer):
    file = serializers.FileField(
        validators=[
            FileExtensionValidator(allowed_extensions=('pdf', 'docx')),
        ],
    )

    def validate_file(self, value):
        if value.size > MAX_DOCUMENT_SIZE_BYTES:
            raise serializers.ValidationError(
                f'Invoice exceeds the {MAX_DOCUMENT_SIZE_BYTES}-byte size limit.'
            )
        return value


class InvoiceListQuerySerializer(serializers.Serializer):
    review_status = serializers.ChoiceField(
        choices=Invoice.ReviewStatus.choices,
        required=False,
    )
    extraction_status = serializers.ChoiceField(
        choices=Invoice.ExtractionStatus.choices,
        required=False,
    )


class InvoiceReviewSerializer(serializers.Serializer):
    review_status = serializers.ChoiceField(
        choices=(
            Invoice.ReviewStatus.APPROVED,
            Invoice.ReviewStatus.REJECTED,
            Invoice.ReviewStatus.ON_HOLD,
        )
    )
    review_notes = serializers.CharField(
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    def to_internal_value(self, data):
        if not hasattr(data, 'keys'):
            return super().to_internal_value(data)
        allowed_fields = {'review_status', 'review_notes'}
        unexpected_fields = set(data.keys()) - allowed_fields
        if unexpected_fields:
            raise serializers.ValidationError(
                {'detail': 'Only review_status and review_notes may be updated.'}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        status_value = attrs['review_status']
        notes = attrs.get('review_notes', '')
        has_meaningful_notes = bool(notes.strip())

        if status_value == Invoice.ReviewStatus.REJECTED and not has_meaningful_notes:
            raise serializers.ValidationError(
                {'review_notes': 'A meaningful note is required to reject an invoice.'}
            )

        invoice = self.instance
        if invoice.extraction_status == Invoice.ExtractionStatus.PROCESSING:
            raise serializers.ValidationError(
                {'review_status': 'Invoices cannot be reviewed while extraction is in progress.'}
            )

        if (
            status_value == Invoice.ReviewStatus.APPROVED
            and invoice.extraction_status != Invoice.ExtractionStatus.COMPLETED
        ):
            raise serializers.ValidationError(
                {'review_status': 'Complete extraction before approving an invoice.'}
            )

        if (
            invoice.extraction_status != Invoice.ExtractionStatus.COMPLETED
            and status_value in (
                Invoice.ReviewStatus.REJECTED,
                Invoice.ReviewStatus.ON_HOLD,
            )
            and not has_meaningful_notes
        ):
            raise serializers.ValidationError(
                {'review_notes': 'Explain the decision when extraction is incomplete.'}
            )
        return attrs


class InvoiceSerializer(serializers.ModelSerializer):
    has_invoice_file = serializers.SerializerMethodField()

    class Meta:
        model = Invoice
        fields = (
            'id',
            'uploaded_by',
            'original_filename',
            'has_invoice_file',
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
            'extraction_status',
            'review_status',
            'review_notes',
            'reviewed_by',
            'reviewed_at',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields

    def get_has_invoice_file(self, instance):
        return bool(instance.invoice_file.name)


class InvoiceDetailSerializer(InvoiceSerializer):
    class Meta(InvoiceSerializer.Meta):
        fields = InvoiceSerializer.Meta.fields + ('extracted_text',)
        read_only_fields = fields
