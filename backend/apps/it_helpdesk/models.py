from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.accounts.models import User


class SupportTicket(models.Model):
    class Category(models.TextChoices):
        HARDWARE = 'HARDWARE', 'Hardware'
        SOFTWARE = 'SOFTWARE', 'Software'
        NETWORK = 'NETWORK', 'Network'
        ACCESS = 'ACCESS', 'Access'
        EMAIL = 'EMAIL', 'Email'
        OTHER = 'OTHER', 'Other'

    class Priority(models.TextChoices):
        LOW = 'LOW', 'Low'
        MEDIUM = 'MEDIUM', 'Medium'
        HIGH = 'HIGH', 'High'
        CRITICAL = 'CRITICAL', 'Critical'

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Open'
        IN_PROGRESS = 'IN_PROGRESS', 'In progress'
        WAITING_FOR_USER = 'WAITING_FOR_USER', 'Waiting for user'
        RESOLVED = 'RESOLVED', 'Resolved'
        CLOSED = 'CLOSED', 'Closed'

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='support_tickets',
    )
    subject = models.CharField(max_length=255)
    description = models.TextField()
    category = models.CharField(max_length=16, choices=Category.choices)
    priority = models.CharField(max_length=10, choices=Priority.choices)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.OPEN,
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='assigned_support_tickets',
        limit_choices_to={'role': User.Role.IT, 'is_active': True},
        null=True,
        blank=True,
    )
    ai_suggested_solution = models.TextField(blank=True, default='')
    resolution = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ('-created_at', '-pk')
        indexes = [
            models.Index(
                fields=('requester', '-created_at'),
                name='helpdesk_requester_created_idx',
            ),
            models.Index(
                fields=('status', '-created_at'),
                name='helpdesk_status_created_idx',
            ),
        ]

    def clean(self):
        super().clean()
        if self.assigned_to_id and (
            self.assigned_to.role != User.Role.IT or not self.assigned_to.is_active
        ):
            raise ValidationError(
                {'assigned_to': 'Only active IT users can be assigned.'}
            )

    def __str__(self):
        return f'Support ticket {self.pk}'
