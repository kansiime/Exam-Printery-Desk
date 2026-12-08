"""Branches: each branch sees and manages only its own records.

Every business record carries a branch. The branch a request works in is worked out from
the signed-in person, at query time:

- a branch manager, printer, store keeper or sales person: their own branch, always;
- the super admin (owner): the branch chosen at the top of the screen (sent as the
  ``X-Branch`` header, or ``?branch=`` for downloads), or every branch when none is chosen;
- no one signed in (public receipt and QR links, webhooks): no filter; those views check
  signatures and tokens themselves.

``Model.objects`` filters by that branch automatically, and new records are saved into it,
so a manager or worker can't read or touch another branch's records even by guessing an id.
Background jobs pick a branch explicitly with ``use_branch``.
"""
import contextvars
from contextlib import contextmanager

from django.db import models
from django.db.models import Q

ALL = "all"  # no branch filter: the super admin looking at every branch, or a public/background job

_request = contextvars.ContextVar("branch_request", default=None)
_override = contextvars.ContextVar("branch_override", default=None)


def _selected_branch(request):
    raw = str(request.headers.get("X-Branch") or request.GET.get("branch") or "").strip()
    if raw.isdigit():
        from accounts.models import Branch
        if Branch.objects.filter(pk=int(raw)).exists():
            return int(raw)
    return ALL


def scope_for(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return ALL
    cached = getattr(request, "_branch_scope", None)
    if cached and cached[0] == user.pk:
        return cached[1]
    value = _selected_branch(request) if user.is_admin else user.branch_id
    request._branch_scope = (user.pk, value)
    return value


def scope():
    """The branch in force: ALL, a branch id, or None (records with no branch, before any branch exists)."""
    forced = _override.get()
    if forced is not None:
        return forced[0]
    request = _request.get()
    return ALL if request is None else scope_for(request)


@contextmanager
def use_branch(value):
    """Work as if in this branch (an id, None or ALL), e.g. in background jobs and public links."""
    token = _override.set((value,))
    try:
        yield
    finally:
        _override.reset(token)


def filter_scope(qs, field="branch", shared_when_none=False):
    s = scope()
    if s == ALL:
        return qs
    if s is None:
        return qs.filter(**{f"{field}__isnull": True})
    q = Q(**{f"{field}_id": s})
    if shared_when_none:
        q |= Q(**{f"{field}__isnull": True})
    return qs.filter(q)


def user_in_scope(user):
    s = scope()
    return s == ALL or user.branch_id == s


def new_branch_id():
    s = scope()
    return None if s == ALL else s


def needs_branch_choice():
    """The super admin is looking at every branch while branches exist: changes need one branch chosen."""
    if scope() != ALL:
        return False
    from accounts.models import Branch
    return Branch.objects.filter(is_active=True).exists()


class BranchManager(models.Manager):
    """Only the records of the branch in force."""

    def get_queryset(self):
        return filter_scope(super().get_queryset(), shared_when_none=getattr(self.model, "SHARED_WHEN_NO_BRANCH", False))


class BranchMiddleware:
    """Remembers the request so model managers can tell which branch it works in."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _request.set(request)
        try:
            return self.get_response(request)
        finally:
            _request.reset(token)


def adopt_orphans(branch):
    """When the first branch is made, everything recorded so far (and every worker) moves into it."""
    from django.apps import apps

    from accounts.models import User

    from .models import Base
    for model in apps.get_app_config("printery").get_models():
        if issubclass(model, Base):
            model.unscoped.filter(branch__isnull=True).update(branch=branch)
    User.objects.filter(branch__isnull=True, is_superuser=False).exclude(role=User.Role.OWNER).update(branch=branch)
