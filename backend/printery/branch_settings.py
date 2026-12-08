"""Settings: prices per copy for each branch, so orders only say how many copies to print.

Each branch has its own prices: BOT, MOT, EOT and other exams by class (mocks, tests during the term) for Baby class
to P.3 and for P.4 to P.7, and one price for any exam that isn't for a class. The branch manager sets their branch's; the super admin sets any branch's (every branch shows when they
look at all branches). New orders take these prices. A term exam that is already running keeps its own prices,
which can still be changed for that exam alone on the Term exams screen. Every change is kept in Change history.
"""
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.models import Branch

from .branching import ALL, scope
from .models import BranchSettings
from .permissions import is_admin, is_boss

FIELDS = ["bot_lower", "bot_upper", "mot_lower", "mot_upper", "eot_lower", "eot_upper", "oth_lower", "oth_upper", "other_price"]
MAX_PRICE = 1_000_000


def settings_for(branch_id):
    """The settings of a branch (None: a business with no branches yet)."""
    obj, _ = BranchSettings.objects.get_or_create(branch_id=branch_id)
    return obj


def current():
    s = scope()
    return settings_for(None if s == ALL else s)


def term_prices(kind, branch_id=None):
    """(lower, upper) prices for a term exam kind, or (None, None) if not set."""
    st = settings_for(branch_id) if branch_id is not None else current()
    k = str(kind).lower()
    return getattr(st, f"{k}_lower", None), getattr(st, f"{k}_upper", None)


def other_price(branch_id=None):
    st = settings_for(branch_id) if branch_id is not None else current()
    return st.other_price


def row(st):
    return {"branch": st.branch_id, "branch_name": st.branch.name if st.branch else "", **{f: getattr(st, f) for f in FIELDS},
            "updated_at": st.updated_at, "updated_by": st.updated_by.display_name if st.updated_by else "",
            "missing": [f for f in FIELDS if getattr(st, f) is None]}


class Boss(BasePermission):
    message = "Only the super admin or a branch manager can change settings."

    def has_permission(self, request, view):
        return is_boss(request)


@api_view(["GET", "PATCH"])
@permission_classes([Boss])
def branch_settings(request):
    """GET: the settings of the branch(es) you run. PATCH {branch, bot_lower, …}: change one branch's prices."""
    if is_admin(request):
        s = scope()
        branches = list(Branch.objects.filter(is_active=True).order_by("name")) if s == ALL else list(Branch.objects.filter(pk=s))
        ids = [b.id for b in branches] or [None]
    else:
        ids = [request.user.branch_id]
    if request.method == "GET":
        return Response([row(settings_for(i)) for i in ids])

    raw = request.data.get("branch")
    branch_id = int(raw) if str(raw or "").isdigit() else None
    if branch_id not in ids:
        if len(ids) == 1 and raw in (None, ""):
            branch_id = ids[0]
        else:
            return Response({"branch": "You can only change the settings of a branch you run."}, status=400)
    st = settings_for(branch_id)
    errors = {}
    for f in FIELDS:
        if f not in request.data:
            continue
        v = request.data.get(f)
        if v in (None, ""):
            setattr(st, f, None)
        else:
            try:
                v = int(v)
            except (TypeError, ValueError):
                errors[f] = "Enter the price in UGX."
                continue
            if not 0 < v <= MAX_PRICE:
                errors[f] = f"Enter a price between 1 and {MAX_PRICE:,} UGX."
                continue
            setattr(st, f, v)
    if errors:
        return Response(errors, status=400)
    st.updated_by = request.user
    st.save()
    return Response(row(st))
