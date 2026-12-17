from rest_framework import serializers

from apps.accounts.models import User

from .models import SupportTicket


class SupportTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupportTicket
        fields = (
            'id',
            'requester',
            'subject',
            'description',
            'category',
            'priority',
            'status',
            'assigned_to',
            'ai_suggested_solution',
            'resolution',
            'created_at',
            'updated_at',
            'resolved_at',
        )
        read_only_fields = (
            'id',
            'requester',
            'status',
            'assigned_to',
            'ai_suggested_solution',
            'resolution',
            'created_at',
            'updated_at',
            'resolved_at',
        )


class TicketStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=SupportTicket.Status.choices)

    def validate_status(self, value):
        ticket = self.context['ticket']
        if value == SupportTicket.Status.RESOLVED and not ticket.resolution.strip():
            raise serializers.ValidationError(
                'Add resolution information before marking the ticket resolved.'
            )
        return value


class TicketAssignmentSerializer(serializers.Serializer):
    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role=User.Role.IT, is_active=True),
        allow_null=True,
    )


class TicketResolutionSerializer(serializers.Serializer):
    resolution = serializers.CharField(trim_whitespace=True)
