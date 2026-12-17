from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import models
from django.utils import timezone


PROCESSING_STALE_TIMEOUT = timedelta(minutes=15)


class EmailRecord(models.Model):
    class Category(models.TextChoices):
        PAYMENT = 'PAYMENT', 'Payment'
        REFUND = 'REFUND', 'Refund'
        ORDER_CONFIRMATION = 'ORDER_CONFIRMATION', 'Order confirmation'
        CANCELLATION = 'CANCELLATION', 'Cancellation'
        DELIVERY = 'DELIVERY', 'Delivery'
        PRODUCT_QUERY = 'PRODUCT_QUERY', 'Product query'
        COMPLAINT = 'COMPLAINT', 'Complaint'
        GENERAL = 'GENERAL', 'General'

    class ProcessingStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        PROCESSING = 'PROCESSING', 'Processing'
        COMPLETED = 'COMPLETED', 'Completed'
        FAILED = 'FAILED', 'Failed'

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='submitted_emails',
    )
    sender_email = models.EmailField(max_length=254)
    subject = models.CharField(max_length=255)
    body = models.TextField()
    received_at = models.DateTimeField(default=timezone.now)
    category = models.CharField(
        max_length=32,
        choices=Category.choices,
        default=Category.GENERAL,
    )
    status = models.CharField(
        max_length=16,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.PENDING,
    )
    processing_token = models.UUIDField(null=True, blank=True, editable=False)
    processing_heartbeat_at = models.DateTimeField(
        null=True,
        blank=True,
        editable=False,
    )
    classification_details = models.JSONField(default=dict, blank=True)
    extracted_information = models.JSONField(default=dict, blank=True)
    retrieved_policy_context = models.JSONField(default=list, blank=True)
    response_draft = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)
        indexes = [
            models.Index(
                fields=('submitted_by', '-created_at'),
                name='email_owner_created_idx',
            ),
            models.Index(
                fields=('status', 'created_at'),
                name='email_status_created_idx',
            ),
            models.Index(
                fields=('category', 'created_at'),
                name='email_category_created_idx',
            ),
        ]

    def clean(self):
        errors = {}
        self.sender_email = (self.sender_email or '').strip()
        try:
            validate_email(self.sender_email)
        except ValidationError:
            errors['sender_email'] = 'Enter a valid sender email address.'

        if not (self.subject or '').strip():
            errors['subject'] = 'Subject cannot be blank.'
        if not (self.body or '').strip():
            errors['body'] = 'Message body cannot be blank.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f'{self.subject} ({self.sender_email})'


class EmailAction(models.Model):
    class ActionType(models.TextChoices):
        DRAFT_CREATED = 'DRAFT_CREATED', 'Draft created'
        APPROVED = 'APPROVED', 'Approved'
        REJECTED = 'REJECTED', 'Rejected'
        SENT = 'SENT', 'Sent'

    email = models.ForeignKey(
        EmailRecord,
        on_delete=models.CASCADE,
        related_name='actions',
    )
    action_type = models.CharField(max_length=16, choices=ActionType.choices)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='email_actions',
    )
    comments = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('timestamp', 'pk')
        indexes = [
            models.Index(
                fields=('email', 'timestamp'),
                name='email_action_time_idx',
            ),
            models.Index(
                fields=('performed_by', 'timestamp'),
                name='email_actor_time_idx',
            ),
        ]

    def __str__(self):
        return f'{self.action_type} for email {self.email_id}'
