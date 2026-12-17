from apps.accounts.models import User
from apps.accounts.permissions import RoleRequired


class IsAdminOrFinanceRole(RoleRequired):
    allowed_roles = frozenset((User.Role.ADMIN, User.Role.FINANCE))
