"""Plain-words status of copies moving between the store and sales people, and the count problems behind them.
Shared by the store, sales, manager and class reports so they all say the same thing."""
from django.utils import timezone

from accounts.models import User


def _day(dt):
    return timezone.localtime(dt).date() if dt else None


def issue_status(x, blind=False):
    """blind=True for the sales person's own copy: they never see how many were issued until their count matched."""
    if x.accepted_at and x.resolved_at:
        return x.resolution or "Decided by the owner"
    if x.accepted_at:
        return "Counted and accepted"
    if x.disputed:
        return ("Still different after counting again: waiting for the owner" if blind
                else f"Disputed: issued {x.qty:,}, counted {x.sales_count or 0:,} twice. Waiting for the owner")
    if not x.handed_at:
        return "Waiting for the store keeper to hand them over"
    if x.count_tries:
        return "Count again together" if blind else f"Count again: they counted {x.sales_count or 0:,}"
    return "Handed over, waiting for the sales person's count"


def return_status(x, blind_store=False, blind_sales=False):
    if x.accepted_at and x.resolved_at:
        return x.resolution or "Decided by the owner"
    if x.accepted_at:
        return "Both counts matched"
    if x.disputed:
        if blind_store or blind_sales:
            return "Still different after counting again: waiting for the owner"
        return f"Disputed: store counted {x.qty:,}, sales person {x.sales_count or 0:,}. Waiting for the owner"
    if not x.counted_at:
        return "Handed back, store keeper to count again" if x.count_tries else "Handed back, waiting for the store keeper's count"
    if blind_sales:
        return "Count again together" if x.count_tries else "Waiting for your count"
    return "Count again together" if x.count_tries else "Waiting for the sales person's count"


def handed_text(x, L):
    if not x.handed_at:
        return "Not yet"
    when = f"{_day(x.handed_at):%d %b}"
    return when if not x.handed_by_id or x.handed_by_id == x.created_by_id else f"{when} by {L.name(x.handed_by_id)}"


def started_by(x, L):
    """Who started the move: store keeper, owner/manager, or the sales person (hand back)."""
    u = L.users.get(x.created_by_id)
    if not u:
        return ""
    job = {User.Role.STORE: "store keeper", User.Role.SALES: "sales person"}.get(u.role, "owner/manager")
    return f"{u.display_name} ({job})"


def count_problems(L, start=None, end=None, user=None):
    """Every count that didn't match after counting again (store vs printer, issue, return), with what was decided.
    user= limits it to ones that person took part in. Each row keeps both numbers so each copy can hide what its reader
    must not see."""
    within = lambda dt: dt is not None and (start is None or _day(dt) >= start) and (end is None or _day(dt) <= end)  # noqa: E731
    name = lambda i: L.exams[i].name if i in L.exams else "Exam"  # noqa: E731
    rows = []

    def took_part(*ids):
        return user is None or user.id in ids

    for r in L.receipts:
        if (r.disputed or r.resolved_at) and within(r.created_at) and took_part(r.created_by_id, r.resolved_by_id):
            rows.append({"date": _day(r.created_at), "what": "Store count vs printer", "exam": name(r.exam_id),
                         "people": f"Store: {L.name(r.created_by_id)}", "kind": "receipt",
                         "a": ("Printer posted", r.printed_qty), "b": ("store counted", None if r.resolved_at else r.qty),
                         "status": (r.resolution or f"Decided by {L.name(r.resolved_by_id)}") if r.resolved_at else "Waiting for the owner",
                         "decided": _day(r.resolved_at), "set": r.qty if r.resolved_at else None})
    for x in L.issues:
        if (x.disputed or x.resolved_at) and within(x.created_at) and took_part(x.created_by_id, x.sales_id, x.handed_by_id, x.resolved_by_id):
            rows.append({"date": _day(x.created_at), "what": "Copies issued", "exam": name(x.exam_id), "kind": "issue",
                         "people": f"{started_by(x, L)} → {L.name(x.sales_id)}",
                         "a": ("Issued", None if x.resolved_at else x.qty), "b": (f"{L.name(x.sales_id)} counted", x.sales_count),
                         "status": issue_status(x), "decided": _day(x.resolved_at), "set": x.qty if x.resolved_at else None})
    for x in list(L.returns) + list(L.pending_returns):
        if (x.disputed or x.resolved_at) and within(x.created_at) and took_part(x.created_by_id, x.sales_id, x.counted_by_id, x.resolved_by_id):
            rows.append({"date": _day(x.created_at), "what": "Copies returned", "exam": name(x.exam_id), "kind": "return",
                         "people": f"{L.name(x.sales_id)} → store ({L.name(x.counted_by_id) if x.counted_by_id else 'store keeper'})",
                         "a": ("Store counted", None if x.resolved_at else x.qty), "b": (f"{L.name(x.sales_id)} counted", x.sales_count),
                         "status": return_status(x), "decided": _day(x.resolved_at), "set": x.qty if x.resolved_at else None})
    return sorted(rows, key=lambda r: (r["date"], r["what"]))


PROBLEM_HEAD = ["Date", "What", "Exam and class", "Who", "The counts", "Status or decision", "Decided on"]


def problem_rows(rows, hide=None):
    """hide="store" for the store keeper's own copy (never the printer's number, nor the sales person's before the owner
    decides); hide="sales" for the sales person's own (never the store's number before the owner decides)."""
    out = []
    for r in rows:
        parts = []
        for side in ("a", "b"):
            label, n = r[side]
            mine_store = (r["kind"] == "receipt" and side == "b") or (r["kind"] in ("issue", "return") and side == "a")
            if n is None:
                continue
            if hide == "store" and not mine_store and (r["kind"] == "receipt" or not r["decided"]):
                continue
            if hide == "sales" and mine_store and not r["decided"]:
                continue
            parts.append(f"{label} {n:,}")
        if r["set"] is not None:
            parts.append(f"set to {r['set']:,}")
        text = " · ".join(parts)
        status = r["status"]
        if not r["decided"] and hide in ("store", "sales"):
            status = "Still different after counting again: waiting for the owner"
        out.append([r["date"], r["what"], r["exam"], r["people"], text[:1].upper() + text[1:], status, r["decided"] or ""])
    return out
