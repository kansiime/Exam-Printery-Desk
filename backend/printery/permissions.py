from rest_framework.permissions import SAFE_METHODS, BasePermission

from accounts.models import User

from .branching import needs_branch_choice

OWNER, MANAGER = User.Role.OWNER, User.Role.MANAGER
PRINTER, STORE, SALES = User.Role.PRINTER, User.Role.STORE, User.Role.SALES

CHOOSE_BRANCH = "You are looking at all branches. Choose a branch at the top of the screen, then try again."


def role_of(request):
    user = request.user
    if not user or not user.is_authenticated:
        return None
    return OWNER if user.is_superuser else user.role


def is_boss(request):
    """The super admin or a branch manager: owner powers (over one branch, for a manager)."""
    return role_of(request) in (OWNER, MANAGER)


def is_admin(request):
    return role_of(request) == OWNER


def _with_manager(rs):
    # Wherever the owner may act, a branch manager may act too, in their own branch.
    rs = tuple(rs or ())
    return rs + (MANAGER,) if OWNER in rs and MANAGER not in rs else rs


def roles(*allowed, read=None):
    """Permission class: `allowed` roles may do anything, `read` roles may only read.

    OWNER means the super admin and branch managers. Branch-only views refuse changes by the
    super admin while they look at all branches (a record must belong to one branch); views
    that aren't about one branch set `branch_free = True`.
    """
    allowed, read = _with_manager(allowed), _with_manager(read)

    class RolePermission(BasePermission):
        message = "Your role does not allow this."

        def has_permission(self, request, view):
            r = role_of(request)
            ok = r in allowed or (request.method in SAFE_METHODS and r in read)
            if ok and r == OWNER and request.method not in SAFE_METHODS and not getattr(view, "branch_free", False) \
                    and needs_branch_choice():
                self.message = CHOOSE_BRANCH
                return False
            return ok

    return RolePermission


class AdminOnly(BasePermission):
    message = "Only the super admin can do this."

    def has_permission(self, request, view):
        return is_admin(request)
