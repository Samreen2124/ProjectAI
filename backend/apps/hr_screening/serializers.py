from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from document_processing import MAX_DOCUMENT_SIZE_BYTES

from .models import Candidate, JobDescription


class JobDescriptionSerializer(serializers.ModelSerializer):
    required_skills = serializers.ListField(
        child=serializers.CharField(max_length=100, allow_blank=False),
        allow_empty=False,
    )

    class Meta:
        model = JobDescription
        fields = (
            'id',
            'title',
            'department',
            'description',
            'required_skills',
            'minimum_experience',
            'created_by',
            'created_at',
            'updated_at',
            'is_active',
        )
        read_only_fields = ('id', 'created_by', 'created_at', 'updated_at')


class ResumeUploadSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=254)
    file = serializers.FileField(
        validators=[
            FileExtensionValidator(allowed_extensions=('pdf', 'docx')),
        ],
    )

    def validate_file(self, value):
        if value.size > MAX_DOCUMENT_SIZE_BYTES:
            raise serializers.ValidationError(
                f'Resume exceeds the {MAX_DOCUMENT_SIZE_BYTES}-byte size limit.'
            )
        return value


class CandidateListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Candidate
        fields = (
            'id',
            'job',
            'full_name',
            'email',
            'ai_analysis',
            'review_status',
            'reviewed_at',
            'created_at',
        )
        read_only_fields = fields


class CandidateDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Candidate
        fields = (
            'id',
            'job',
            'full_name',
            'email',
            'resume_text',
            'ai_analysis',
            'review_status',
            'hr_notes',
            'reviewed_by',
            'reviewed_at',
            'created_at',
            'updated_at',
        )
        read_only_fields = fields


class CandidateReviewSerializer(serializers.ModelSerializer):
    review_status = serializers.ChoiceField(
        choices=(
            Candidate.ReviewStatus.SHORTLISTED,
            Candidate.ReviewStatus.REJECTED,
            Candidate.ReviewStatus.ON_HOLD,
        )
    )
    hr_notes = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Candidate
        fields = ('review_status', 'hr_notes')
