from rest_framework.permissions import BasePermission

from apps.accounts.models import User


class IsEmailRecordOwnerOrAdmin(BasePermission):
    def has_object_permission(self, request, view, obj):
        return (
            request.user.role == User.Role.ADMIN
            or obj.submitted_by_id == request.user.pk
        )
