from rest_framework.permissions import BasePermission

from .models import User


class RoleRequired(BasePermission):
    allowed_roles = frozenset()

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.role in self.allowed_roles
        )


class IsAdminRole(RoleRequired):
    allowed_roles = frozenset((User.Role.ADMIN,))


class IsHRRole(RoleRequired):
    allowed_roles = frozenset((User.Role.HR,))


class IsFinanceRole(RoleRequired):
    allowed_roles = frozenset((User.Role.FINANCE,))


class IsITRole(RoleRequired):
    allowed_roles = frozenset((User.Role.IT,))


class IsEmployeeRole(RoleRequired):
    allowed_roles = frozenset((User.Role.EMPLOYEE,))


class IsAdminOrHRRole(RoleRequired):
    allowed_roles = frozenset((User.Role.ADMIN, User.Role.HR))
