from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models

from .storage import PrivateResumeStorage


def validate_required_skills(value):
    if not isinstance(value, list) or not value:
        raise ValidationError('Provide at least one required skill.')
    if any(not isinstance(skill, str) or not skill.strip() for skill in value):
        raise ValidationError('Required skills must be non-empty strings.')


def resume_upload_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in {'.pdf', '.docx'}:
        suffix = '.bin'
    return f'resumes/{uuid4().hex}{suffix}'


class JobDescription(models.Model):
    title = models.CharField(max_length=200)
    department = models.CharField(max_length=100)
    description = models.TextField()
    required_skills = models.JSONField(
        default=list,
        validators=[validate_required_skills],
    )
    minimum_experience = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='created_job_descriptions',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('-created_at',)

    def __str__(self):
        return self.title


class Candidate(models.Model):
    class ReviewStatus(models.TextChoices):
        PENDING = 'PENDING', 'Pending'
        SHORTLISTED = 'SHORTLISTED', 'Shortlisted'
        REJECTED = 'REJECTED', 'Rejected'
        ON_HOLD = 'ON_HOLD', 'On hold'

    job = models.ForeignKey(
        JobDescription,
        on_delete=models.CASCADE,
        related_name='candidates',
    )
    full_name = models.CharField(max_length=150)
    email = models.EmailField(max_length=254)
    resume_file = models.FileField(
        upload_to=resume_upload_path,
        storage=PrivateResumeStorage(),
        validators=[
            FileExtensionValidator(allowed_extensions=('pdf', 'docx')),
        ],
        max_length=255,
    )
    resume_text = models.TextField(blank=True)
    ai_analysis = models.JSONField(default=dict, blank=True)
    review_status = models.CharField(
        max_length=16,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
    )
    hr_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='reviewed_candidates',
        null=True,
        blank=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at',)

    def __str__(self):
        return f'{self.full_name} - {self.job.title}'
