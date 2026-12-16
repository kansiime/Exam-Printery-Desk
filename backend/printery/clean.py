"""Start fresh: delete every business record but keep the people and the setup.

Kept: user accounts and their sign-ins/sessions, branches, Settings (prices, smart check limits),
school term dates, and the phones' alert subscriptions and keys.
Deleted: exams and term exams, printing, store counts, issues and returns, schools, sales, payments,
cash, expenses, checks, mobile money lines, corrections, notifications, weekly reports, photos, feedback,
and the change history of all of these.
"""
from django.apps import apps
from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .permissions import AdminOnly

KEEP = {"SchoolTerm", "BranchSettings", "PushSubscription", "PushKeys"}


def _targets():
    live, history = [], []
    for m in apps.get_app_config("printery").get_models():
        name = m.__name__
        if name.startswith("Historical"):
            if name.removeprefix("Historical") not in KEEP:
                history.append(m)
        elif name not in KEEP:
            live.append(m)
    return live, history


@transaction.atomic
def clean_business_data():
    """Deletes in whatever order the links allow; history last (deleting records adds history rows)."""
    live, history = _targets()
    counts = {}
    left = list(live)
    for _ in range(len(live) + 2):
        stuck = []
        for m in left:
            try:
                with transaction.atomic():
                    n, _detail = m._base_manager.all().delete()
                counts[m.__name__] = counts.get(m.__name__, 0) + n
            except (ProtectedError, RestrictedError):
                stuck.append(m)
        if not stuck:
            break
        left = stuck
    else:
        raise RuntimeError("Could not delete: " + ", ".join(m.__name__ for m in left))
    for m in history:
        m._base_manager.all().delete()
    return {k: v for k, v in counts.items() if v}


@api_view(["POST"])
@permission_classes([AdminOnly])
def start_fresh(request):
    d = request.data
    if not d.get("backup"):
        return Response({"detail": "Tick that you made a backup first (for example a Neon branch)."}, status=400)
    if str(d.get("confirm", "")).strip() != "DELETE":
        return Response({"confirm": "Type DELETE in capital letters to confirm."}, status=400)
    if not request.user.check_password(d.get("password") or ""):
        return Response({"password": "That is not your password."}, status=400)
    counts = clean_business_data()
    from . import notify as N
    from .permissions import OWNER
    from .models import Notification
    N.tell_roles([OWNER], f"{request.user.display_name} deleted all records to start fresh",
                 "Users, branches, Settings and term dates were kept.", "/owner/settings", Notification.Level.INFO)
    return Response({"deleted": counts, "total": sum(counts.values())})
start_fresh.branch_free = True
