"""Change history: who created, changed or cancelled what, and when, across the whole system.

Everyone is accountable: managers and the super admin see everyone's actions in their branch,
and every worker sees their own ("My activity"), including each time they signed in.

django-simple-history keeps a copy of every record each time it is saved; this turns those
copies into one readable list with the fields that changed (old value → new value).
"""
from datetime import datetime

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import Branch, SignIn, User

from . import models as m
from .branching import ALL, filter_scope, scope
from .permissions import is_boss

# What appears in the history, with a plain name for each kind of record.
TRACKED = [
    (m.ExamSeries, "Term exam"), (m.Exam, "Print order"), (m.PrintRun, "Printing"), (m.OtherPrint, "Other printing"), (m.StoreReceipt, "Store count"),
    (m.Issue, "Copies issued"), (m.Return, "Copies returned"), (m.School, "School"), (m.Visit, "Sale"), (m.Payment, "Debt payment"),
    (m.CashHandover, "Cash to store"), (m.OwnerHandover, "Cash to owner"), (m.PaperIssue, "Paper"), (m.StockCount, "Surprise count"),
    (m.SchoolCheck, "School check"), (m.DayClose, "Day close"), (m.Expense, "Expense"), (m.DebtNote, "Debt note"),
    (m.CorrectionRequest, "Mistake report"), (User, "Account"), (Branch, "Branch"),
]
SIGN_IN = "Sign-in"
HIDDEN_FIELDS = {"password", "last_login", "failed_logins", "history_change_reason", "client_id", "code_hash"}
ACTION = {"+": "created", "~": "changed", "-": "deleted"}


def describe(kind, h):
    """A short label for the record as it was at that moment."""
    g = lambda name: getattr(h, name, None)  # noqa: E731
    try:
        if kind == "Account":
            name = f"{h.first_name} {h.last_name}".strip() or h.username
            return f"{name} ({dict(User.Role.choices).get(h.role, h.role)})"
        if kind == "Term exam":
            return f"{h.kind} Term {h.term} {h.year}"
        if kind in ("Print order", "School", "Branch"):
            return h.name
        if kind == "Sale":
            return f"{g('copies')} copies to {h.school.name} ({h.exam.name}), delivery note {g('note_no')}"
        if kind == "Debt payment":
            return f"UGX {g('amount'):,} from {h.visit.school.name}"
        if kind in ("Printing", "Store count", "Copies issued", "Copies returned"):
            extra = f" to {h.sales.display_name}" if kind == "Copies issued" else f" from {h.sales.display_name}" if kind == "Copies returned" else ""
            return f"{h.exam.name}: {g('qty') if g('qty') is not None else '–'} copies{extra}"
        if kind in ("Cash to store", "Cash to owner", "Expense"):
            return f"UGX {g('amount'):,}" + (f" from {h.sales.display_name}" if kind == "Cash to store" else "")
        if kind == "Day close":
            return f"{h.sales.display_name}, {g('date')}"
        if kind == "Debt note":
            return f"{h.school.name}: {g('text')[:60]}"
    except Exception:
        pass
    return f"#{h.id}"


def field_label(model, name):
    try:
        return str(model._meta.get_field(name).verbose_name).capitalize()
    except Exception:
        return name.replace("_", " ").capitalize()


def show(value):
    if value is None or value == "":
        return "–"
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%d %b %Y %H:%M")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, int) and abs(value) >= 1000:
        return f"{value:,}"
    return str(value)[:120]


def _before(qs, before, field="history_date"):
    if before:
        try:
            return qs.filter(**{f"{field}__lt": datetime.fromisoformat(before.replace("Z", "+00:00"))})
        except ValueError:
            pass
    return qs


def device_label(ua):
    """'Chrome on Android' from a browser's User-Agent text."""
    if not ua:
        return "Unknown device"
    os_name = next((n for k, n in [("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"),
                                   ("Mac OS", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")] if k in ua), "")
    browser = next((n for k, n in [("Edg/", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"),
                                   ("Chrome/", "Chrome"), ("Safari/", "Safari")] if k in ua), "")
    return " on ".join(x for x in (browser, os_name) if x) or ua[:60]


def _branch_names():
    return {b.id: b.name for b in Branch.objects.all()}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def history(request):
    """?person=<user id>&kind=<Sale|Printing|…>&before=<ISO time>&limit=<n>

    Managers and the super admin: everyone in the branch in force. Everyone else: only their own actions."""
    boss = is_boss(request)
    person = request.query_params.get("person") if boss else str(request.user.id)
    kind_filter = request.query_params.get("kind")
    before = request.query_params.get("before")
    try:
        limit = min(int(request.query_params.get("limit") or 60), 200)
    except ValueError:
        limit = 60
    branches = _branch_names()
    show_branch = scope() == ALL and bool(branches)
    rows = []
    for model, kind in TRACKED:
        if kind_filter and kind != kind_filter:
            continue
        if kind == "Branch" and scope() != ALL:
            continue
        qs = model.history.select_related("history_user").order_by("-history_date")
        if kind != "Branch":
            qs = filter_scope(qs)
        if person and person.isdigit():
            qs = qs.filter(history_user_id=int(person))
        qs = _before(qs, before)
        for h in qs[:limit]:
            changes = []
            if h.history_type == "~":
                prev = h.prev_record
                if prev is not None:
                    for c in h.diff_against(prev).changes:
                        if c.field in HIDDEN_FIELDS:
                            continue
                        changes.append({"field": field_label(model, c.field), "old": show(c.old), "new": show(c.new)})
                if not changes:
                    continue  # saved with nothing visible changed
            cancelled = any(c["field"].lower().startswith("cancelled at") and c["old"] == "–" for c in changes)
            rows.append({
                "at": h.history_date, "kind": kind, "record_id": h.id, "label": describe(kind, h),
                "action": "cancelled" if cancelled else ACTION.get(h.history_type, "changed"),
                "by": (h.history_user.get_full_name() or h.history_user.username) if h.history_user else "System",
                "by_id": h.history_user_id, "changes": changes,
                "branch": branches.get(getattr(h, "branch_id", None), "") if show_branch else "",
            })
    if not kind_filter or kind_filter == SIGN_IN:
        qs = filter_scope(SignIn.objects.select_related("user"), field="user__branch").order_by("-at")
        if person and person.isdigit():
            qs = qs.filter(user_id=int(person))
        for s in _before(qs, before, "at")[:limit]:
            name = (s.user.get_full_name() or s.user.username) if s.user else s.username
            rows.append({"at": s.at, "kind": SIGN_IN, "record_id": s.id, "label": device_label(s.device),
                         "action": "signed in" if s.success else "failed to sign in", "by": name, "by_id": s.user_id,
                         "changes": [{"field": "Address", "old": "–", "new": s.ip or "–"}],
                         "branch": branches.get(s.user.branch_id, "") if show_branch and s.user else ""})
    rows.sort(key=lambda r: r["at"], reverse=True)
    rows = rows[:limit]
    people = filter_scope(User.objects.all()) if boss else User.objects.filter(pk=request.user.pk)
    return Response({"items": rows, "kinds": [k for _, k in TRACKED if k != "Branch" or scope() == ALL] + [SIGN_IN],
                     "people": [{"id": u.id, "name": u.get_full_name() or u.username} for u in people.order_by("first_name")],
                     "next_before": rows[-1]["at"] if len(rows) == limit else None})
