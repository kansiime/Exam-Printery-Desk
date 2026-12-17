"""Each person's own dashboard: a greeting, this week's numbers, a 7-day chart of their work,
what is waiting for them and their streak (days in a row with work recorded).

GET /api/my-dashboard/ answers for whoever is signed in, so every role sees their own work.
Counts stay blind: the store keeper and sales people see how many jobs wait, never the quantity
they are about to count."""
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from accounts.models import User

from .models import Method, Visit
from .services import Ledger

DAYS = 7


def _day(dt):
    return timezone.localtime(dt).date() if hasattr(dt, "tzinfo") else dt


def _series(totals, today):
    """The last 7 days, oldest first, with this week's total and last week's for comparison."""
    days = [today - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    pts = [{"date": d.isoformat(), "label": d.strftime("%a"), "value": round(totals.get(d, 0))} for d in days]
    week = sum(p["value"] for p in pts)
    last = round(sum(totals.get(today - timedelta(days=i), 0) for i in range(DAYS, 2 * DAYS)))
    best = max(pts, key=lambda p: p["value"]) if week else None
    return {"points": pts, "week": week, "last_week": last, "best": best}


def _streak(active, today):
    """Days in a row with work, up to today (or up to yesterday if nothing yet today)."""
    d = today if today in active else today - timedelta(days=1)
    n = 0
    while d in active:
        n += 1
        d -= timedelta(days=1)
    return n


def _week(dates_values, today):
    start = today - timedelta(days=DAYS - 1)
    return sum(v for d, v in dates_values if start <= d <= today)


def _owner(L, user, today):
    money = defaultdict(float)
    for v in L.visits:
        money[v.date] += v.paid
    for p in L.payments:
        money[_day(p.created_at)] += p.amount
    sold = [(v.date, v.copies) for v in L.visits]
    printed = {p.exam_id for p in L.prints if p.done_at}
    counted = {r.exam_id for r in L.receipts}
    open_exams = [e for e in L.exams.values() if not e.closed_at]
    to_print = sum(1 for e in open_exams if e.id not in printed)
    to_count = sum(1 for e in open_exams if e.id in printed and e.id not in counted)
    debt = sum(L.visit_debt(v) for v in L.visits)
    prices = sum(1 for v in L.visits if v.price_status == Visit.PriceStatus.PENDING)
    sc = L.store_cash()
    cash_out = sum(v.paid for v in L.visits if v.method == Method.CASH) + sum(
        p.amount for p in L.payments if p.sales_id and p.method == Method.CASH) - sc["confirmed"]
    best_seller = None
    week_start = today - timedelta(days=DAYS - 1)
    by_seller = defaultdict(int)
    for v in L.visits:
        if v.date >= week_start:
            by_seller[v.sales_id] += v.copies
    if by_seller:
        sid, n = max(by_seller.items(), key=lambda kv: kv[1])
        best_seller = f"Top sales person this week: {L.name(sid)}, {n:,} copies."
    todo = [t for t in [
        {"text": "store counts to decide (didn't match the printer)", "count": sum(1 for r in L.receipts if r.disputed), "href": "/owner"},
        {"text": "returns to decide (store and sales person counted differently)", "count": sum(1 for x in L.pending_returns if x.disputed), "href": "/owner"},
        {"text": "copies given out where the counts differ, to decide", "count": sum(1 for x in L.issues if x.disputed and not x.accepted_at), "href": "/owner"},
        {"text": "classes to print", "count": to_print, "href": "/owner/series?tab=print"},
        {"text": "printed, waiting for the store to count", "count": to_count, "href": "/store"},
        {"text": "prices to approve", "count": prices, "href": "/owner"},
        {"text": "UGX handed over by the store, to confirm", "count": sc["unconfirmed"], "href": "/cash", "money": True},
    ] if t["count"]]
    return {
        "tagline": "Here is how the business is doing this week.",
        "chart": {"title": "Money received, last 7 days", "unit": "UGX", **_series(money, today)},
        "tiles": [
            {"label": "Money in this week", "value": round(_week(money.items(), today)), "unit": "UGX"},
            {"label": "Copies sold this week", "value": _week(sold, today)},
            {"label": "Cash not with you", "value": round(cash_out), "unit": "UGX", "bad": cash_out > 0, "href": "/cash"},
            {"label": "Schools owe", "value": round(debt), "unit": "UGX", "bad": debt > 0, "href": "/debts"},
        ],
        "todo": todo,
        "highlight": best_seller,
        "active": {v.date for v in L.visits},
        "streak_word": "days in a row with sales",
    }


def _printer(L, user, today):
    mine = [p for p in L.prints if p.created_by_id == user.id]
    copies = defaultdict(int)
    for p in mine:
        if p.done_at:
            copies[_day(p.done_at)] += p.qty or 0
    started = {p.exam_id for p in L.prints}
    waiting = sum(1 for e in L.exams.values() if not e.closed_at and e.id not in started)
    running = sum(1 for p in mine if not p.done_at)
    todo = [t for t in [
        {"text": "jobs printing: post the count when finished", "count": running, "href": "/print"},
        {"text": "classes waiting to print", "count": waiting, "href": "/print"},
    ] if t["count"]]
    return {
        "tagline": "Your printing this week.",
        "chart": {"title": "Copies you printed, last 7 days", "unit": "copies", **_series(copies, today)},
        "tiles": [
            {"label": "Printed today", "value": copies.get(today, 0)},
            {"label": "Printed this week", "value": _week(copies.items(), today)},
            {"label": "Classes waiting", "value": waiting, "href": "/print"},
            {"label": "Printing now", "value": running},
        ],
        "todo": todo,
        "active": set(copies),
        "streak_word": "days in a row printing",
    }


def _store(L, user, today):
    issued = defaultdict(int)
    for x in L.issues:
        issued[_day(x.created_at)] += x.qty
    printed = {p.exam_id for p in L.prints if p.done_at}
    counted = {r.exam_id for r in L.receipts}
    open_ids = {e.id for e in L.exams.values() if not e.closed_at}
    to_count = len((printed - counted) & open_ids)
    in_store = sum(r.qty for r in L.receipts if r.exam_id in open_ids) - sum(
        x.qty for x in L.issues if x.exam_id in open_ids) + sum(x.qty for x in L.returns if x.exam_id in open_ids)
    cash = L.store_cash(user.id)
    not_accepted = sum(1 for x in L.issues if not x.accepted_at)
    to_hand = sum(1 for x in L.issues if not x.handed_at and not x.accepted_at)
    todo = [t for t in [
        {"text": "printed exams to fold and count", "count": to_count, "href": "/store"},
        {"text": "copies given by the owner or manager, to hand over", "count": to_hand, "href": "/store/issue"},
        {"text": "classes given out, not yet counted by the sales person", "count": not_accepted, "href": "/store/issue"},
        {"text": "copies handed back by sales people, to count", "count": sum(1 for x in L.pending_returns if not x.counted_at and not x.disputed), "href": "/store/returns"},
        {"text": "returns waiting for the sales person's count", "count": sum(1 for x in L.pending_returns if x.counted_at and not x.disputed), "href": "/store/returns"},
        {"text": "UGX with you, to hand to the manager", "count": cash["held"], "href": "/cash", "money": True},
    ] if t["count"]]
    active = {_day(x.created_at) for x in L.issues if x.created_by_id == user.id} | {
        _day(r.created_at) for r in L.receipts if r.created_by_id == user.id} | {
        _day(x.created_at) for x in L.returns if x.created_by_id == user.id}
    return {
        "tagline": "Your store this week.",
        "chart": {"title": "Copies issued to sales people, last 7 days", "unit": "copies", **_series(issued, today)},
        "tiles": [
            {"label": "To count", "value": to_count, "href": "/store"},
            {"label": "Copies in store", "value": max(in_store, 0)},
            {"label": "Issued this week", "value": _week(issued.items(), today)},
            {"label": "Cash with me", "value": cash["held"], "unit": "UGX", "href": "/cash"},
        ],
        "todo": todo,
        "active": active,
        "streak_word": "days in a row in the store",
    }


def _sales(L, user, today):
    st = L.sales_stats(user.id)
    mine = [v for v in L.visits if v.sales_id == user.id]
    sold = defaultdict(int)
    for v in mine:
        sold[v.date] += v.copies
    week_start = today - timedelta(days=DAYS - 1)
    overdue = sum(1 for v in mine if v.due and v.due < today and L.visit_debt(v) > 0)
    pending = len(st["pending_issues"])
    by_seller = defaultdict(int)
    for v in L.visits:
        if v.date >= week_start:
            by_seller[v.sales_id] += v.copies
    rank, highlight = None, None
    if by_seller.get(user.id):
        order = sorted(by_seller.values(), reverse=True)
        rank = order.index(by_seller[user.id]) + 1
        others = len(L.sales_people())
        highlight = f"You are number {rank} of {others} sales people this week." if others > 1 else None
    schools = defaultdict(int)
    for v in mine:
        if v.date >= week_start:
            schools[v.school.name] += v.copies
    if schools:
        top, n = max(schools.items(), key=lambda kv: kv[1])
        highlight = (highlight + " " if highlight else "") + f"Best school this week: {top} ({n:,} copies)."
    todo = [t for t in [
        {"text": "classes of copies to collect or count", "count": pending, "href": "/field/copies"},
        {"text": "returns to confirm (how many you handed back)", "count": sum(1 for x in L.pending_returns if x.id in st["pending_returns"] and x.counted_at), "href": "/field/copies"},
        {"text": "UGX cash to hand in to the store", "count": st["cash_held"], "href": "/field", "money": True},
        {"text": "school debts past their due date", "count": overdue, "href": "/debts"},
    ] if t["count"]]
    return {
        "tagline": "Your sales this week.",
        "chart": {"title": "Copies you sold, last 7 days", "unit": "copies", **_series(sold, today)},
        "tiles": [
            {"label": "Copies with me", "value": st["holding"]},
            {"label": "Sold this week", "value": _week(sold.items(), today)},
            {"label": "Cash to hand in", "value": st["cash_held"], "unit": "UGX", "bad": st["cash_held"] > 0},
            {"label": "My schools owe", "value": st["debt"], "unit": "UGX", "href": "/debts"},
        ],
        "todo": todo,
        "highlight": highlight,
        "active": set(sold),
        "streak_word": "days in a row selling",
    }


BUILDERS = {User.Role.PRINTER: _printer, User.Role.STORE: _store, User.Role.SALES: _sales}


@api_view(["GET"])
def my_dashboard(request):
    user = request.user
    today = timezone.localdate()
    L = Ledger()
    data = BUILDERS.get(user.role, _owner)(L, user, today)
    active = data.pop("active")
    data["streak"] = _streak(active, today)
    data.setdefault("highlight", None)
    data["name"] = user.first_name or ""
    data["role"] = user.role
    data["today"] = today.isoformat()
    return Response(data)

