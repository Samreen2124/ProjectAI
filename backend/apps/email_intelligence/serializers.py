from django.utils import timezone
from rest_framework import serializers

from .models import (
    PROCESSING_STALE_TIMEOUT,
    EmailAction,
    EmailRecord,
)


class EmailActionSerializer(serializers.ModelSerializer):
    performed_by_name = serializers.CharField(
        source='performed_by.full_name',
        read_only=True,
    )

    class Meta:
        model = EmailAction
        fields = (
            'id',
            'action_type',
            'performed_by_name',
            'comments',
            'timestamp',
        )
        read_only_fields = fields


class EmailRecordListSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmailRecord
        fields = (
            'id',
            'sender_email',
            'subject',
            'received_at',
            'category',
            'status',
            'created_at',
        )
        read_only_fields = fields


class EmailRecordSerializer(serializers.ModelSerializer):
    actions = EmailActionSerializer(many=True, read_only=True)
    processing_stale = serializers.SerializerMethodField()

    class Meta:
        model = EmailRecord
        fields = (
            'id',
            'sender_email',
            'subject',
            'body',
            'received_at',
            'category',
            'status',
            'processing_stale',
            'classification_details',
            'extracted_information',
            'retrieved_policy_context',
            'response_draft',
            'created_at',
            'updated_at',
            'actions',
        )
        read_only_fields = (
            'id',
            'category',
            'status',
            'processing_stale',
            'classification_details',
            'extracted_information',
            'retrieved_policy_context',
            'response_draft',
            'created_at',
            'updated_at',
            'actions',
        )

    def get_processing_stale(self, instance):
        if instance.status != EmailRecord.ProcessingStatus.PROCESSING:
            return False
        last_heartbeat = instance.processing_heartbeat_at or instance.updated_at
        return last_heartbeat <= timezone.now() - PROCESSING_STALE_TIMEOUT

    def validate_sender_email(self, value):
        return value.strip()

    def validate_subject(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Subject cannot be blank.')
        return value

    def validate_body(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Message body cannot be blank.')
        return value
