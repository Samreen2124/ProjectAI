from apps.accounts.models import User
from apps.accounts.permissions import RoleRequired


_TICKET_ROLES = frozenset(User.Role.values)
_TICKET_CREATORS = frozenset(
    (User.Role.EMPLOYEE, User.Role.HR, User.Role.FINANCE)
)


class CanListCreateTickets(RoleRequired):
    allowed_roles = _TICKET_ROLES

    def has_permission(self, request, view):
        if not super().has_permission(request, view):
            return False
        return (
            request.method != 'POST'
            or request.user.role in _TICKET_CREATORS
        )


class CanReadTickets(RoleRequired):
    allowed_roles = _TICKET_ROLES
