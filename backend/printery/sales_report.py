"""A sales person's own report for a period: copies received and returned, what they sold to each school,
money collected and handed in, schools that still owe, commission and day closes. PDF or Excel.

A sales person gets only their own; the manager picks anyone in the branch (?sales=ID).
"""
from datetime import datetime
from decimal import Decimal

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import User

from .models import LEVELS, DayClose, Method
from .notify import OWNER, SALES
from .permissions import is_boss, roles
from .moves import PROBLEM_HEAD, count_problems, issue_status, problem_rows, return_status, started_by
from .services import Ledger


def parse(v):
    try:
        return datetime.strptime(v, "%Y-%m-%d").date() if v else None
    except ValueError:
        return None


def period(request):
    """?from=&to= (either may be left out); ?period=all for everything. Default: the current school term."""
    start, end = parse(request.query_params.get("from")), parse(request.query_params.get("to"))
    if start or end or request.query_params.get("period") == "all":
        return start, end
    from .term_printing import term_dates
    today = timezone.localdate()
    for t in (1, 2, 3):
        a, b, _ = term_dates(today.year, t)
        if a <= today <= b:
            return a, b
    return None, None


def label(start, end):
    if not start and not end:
        return "All time"
    return f"{start:%d %b %Y} to {end:%d %b %Y}" if start and end else f"From {start:%d %b %Y}" if start else f"Up to {end:%d %b %Y}"


def sales_report(user, start, end, L=None, blind=False):
    """blind=True for the sales person's own copy: copies waiting for their count, and the store's count of returns
    not yet agreed, are not shown as numbers."""
    L = L or Ledger()
    today = timezone.localdate()
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    exam_name = lambda i: L.exams[i].name if i in L.exams else "Exam"  # noqa: E731

    mine = [v for v in L.visits if v.sales_id == user.id]
    sold = sorted((v for v in mine if within(v.date)), key=lambda v: (v.date, v.id))
    later = sorted((p for p in L.payments if p.sales_id == user.id and within(day(p.created_at))), key=lambda p: p.created_at)
    visit_by_id = {v.id: v for v in L.visits}
    received = sorted((x for x in L.issues if x.sales_id == user.id and x.accepted_at and within(day(x.accepted_at))), key=lambda x: x.accepted_at)
    returned = sorted((x for x in L.returns if x.sales_id == user.id and within(day(x.created_at))), key=lambda x: x.created_at)
    handed = sorted((c for c in L.cash if c.sales_id == user.id and within(day(c.created_at))), key=lambda c: c.created_at)
    waiting = sorted((x for x in L.issues if x.sales_id == user.id and not x.accepted_at), key=lambda x: x.created_at)
    returns_waiting = sorted((x for x in L.pending_returns if x.sales_id == user.id), key=lambda x: x.created_at)
    problems = count_problems(L, start, end, user)

    by_exam = {}
    for v in sold:
        e = L.exams.get(v.exam_id)
        order = (e.series_id or 0, e.order_no, LEVELS.index(e.level) if e.level in LEVELS else 99, e.name) if e else (0, 0, 99, "")
        r = by_exam.setdefault(v.exam_id, {"exam": exam_name(v.exam_id), "schools": set(), "copies": 0, "value": 0, "paid": 0, "owes": 0, "order": order})
        r["schools"].add(v.school_id)
        r["copies"] += v.copies
        r["value"] += L.visit_value(v)
        r["paid"] += v.paid
        r["owes"] += L.visit_debt(v)
    for r in by_exam.values():
        r["schools"] = len(r["schools"])
    by_school = {}
    for v in sold:
        r = by_school.setdefault(v.school_id, {"school": v.school.name, "phone": v.school.phone, "sales": 0, "copies": 0, "value": 0, "owes": 0})
        r["sales"] += 1
        r["copies"] += v.copies
        r["value"] += L.visit_value(v)
        r["owes"] += L.visit_debt(v)

    cash_at_sale = sum(v.paid for v in sold if v.method == Method.CASH)
    momo_at_sale = sum(v.paid for v in sold if v.method == Method.MOMO)
    cash_later = sum(p.amount for p in later if p.method == Method.CASH)
    momo_later = sum(p.amount for p in later if p.method == Method.MOMO)
    collected = cash_at_sale + momo_at_sale + cash_later + momo_later
    rate = Decimal(user.commission_percent or 0)
    st = L.sales_stats(user.id)
    owing = {}
    for v in mine:
        d = L.visit_debt(v)
        if d > 0:
            r = owing.setdefault(v.school_id, {"school": v.school.name, "phone": v.school.phone, "owes": 0, "oldest_days": 0, "overdue": 0, "due": None})
            r["owes"] += d
            r["oldest_days"] = max(r["oldest_days"], (today - v.date).days)
            if v.due and v.due < today:
                r["overdue"] += d
            if v.due and (r["due"] is None or v.due < r["due"]):
                r["due"] = v.due
    closes = [c for c in DayClose.objects.filter(sales=user).order_by("date") if within(c.date)]
    return {
        "name": user.display_name, "phone": user.phone, "period": label(start, end), "from": start, "to": end,
        "summary": {
            "copies_received": sum(x.qty for x in received), "copies_returned": sum(x.qty for x in returned),
            "copies_sold": sum(v.copies for v in sold), "sales": len(sold), "schools": len({v.school_id for v in sold}),
            "value": sum(L.visit_value(v) for v in sold), "paid_at_sale": cash_at_sale + momo_at_sale,
            "cash_at_sale": cash_at_sale, "momo_at_sale": momo_at_sale, "cash_later": cash_later, "momo_later": momo_later,
            "collected": collected, "handed_to_store": sum(c.amount for c in handed),
            "commission_percent": float(rate), "commission": int(rate * collected / 100),
            "holding_now": st["holding"], "cash_held_now": st["cash_held"], "waiting_count": len(waiting),
            "returns_waiting": len(returns_waiting), "problems": len(problems), "decided": sum(1 for p in problems if p["decided"]),
            "owed_by_schools_now": sum(r["owes"] for r in owing.values()), "overdue_now": sum(r["overdue"] for r in owing.values()),
        },
        "by_exam": [{k: v for k, v in r.items() if k != "order"} for r in sorted(by_exam.values(), key=lambda r: r["order"])],
        "by_school": sorted(by_school.values(), key=lambda r: -r["value"]),
        "sales": [{"date": v.date, "school": v.school.name, "exam": exam_name(v.exam_id), "copies": v.copies,
                   "price": v.price, "value": L.visit_value(v), "paid": v.paid, "method": v.get_method_display(), "ref": v.momo_id,
                   "note_no": v.note_no, "serials": v.serials, "owes_now": L.visit_debt(v), "due": v.due} for v in sold],
        "payments": [{"date": day(p.created_at), "school": visit_by_id[p.visit_id].school.name if p.visit_id in visit_by_id else "",
                      "exam": exam_name(visit_by_id[p.visit_id].exam_id) if p.visit_id in visit_by_id else "", "amount": p.amount,
                      "method": p.get_method_display(), "ref": p.momo_id} for p in later],
        "stock": sorted([{"date": day(x.accepted_at), "exam": exam_name(x.exam_id), "received": x.qty, "returned": 0, "serials": x.serials or "",
                          "store": started_by(x, L) + (f", handed over by {L.name(x.handed_by_id)}" if x.handed_by_id and x.handed_by_id != x.created_by_id else ""),
                          "how": issue_status(x)} for x in received]
                        + [{"date": day(x.accepted_at or x.created_at), "exam": exam_name(x.exam_id), "received": 0, "returned": x.qty,
                            "serials": x.serials or "", "store": L.name(x.counted_by_id or x.created_by_id),
                            "how": ("You handed back. " if x.created_by_id == user.id else "Store recorded. ") + return_status(x)}
                           for x in returned], key=lambda r: r["date"]),
        "waiting": [{"date": day(x.created_at), "what": "Copies given to you", "exam": exam_name(x.exam_id), "by": started_by(x, L),
                     "yours": x.sales_count if x.count_tries else None, "theirs": None if blind else x.qty,
                     "status": issue_status(x, blind=blind)} for x in waiting]
                   + [{"date": day(x.created_at), "what": "Copies you handed back", "exam": exam_name(x.exam_id), "by": started_by(x, L),
                       "yours": x.sales_count, "theirs": None if (blind or not x.counted_at) else x.qty,
                       "status": return_status(x, blind_sales=blind)} for x in returns_waiting],
        "problems": problem_rows(problems, hide="sales" if blind else None),
        "cash": [{"date": day(c.created_at), "amount": c.amount, "store": L.name(c.created_by_id)} for c in handed],
        "owing": sorted(owing.values(), key=lambda r: -r["owes"]),
        "closes": [{"date": c.date, "copies_gap": sum(abs(x) for x in c.copy_gaps.values()), "cash_gap": c.cash_gap,
                    "store": c.store_result or "Not checked yet", "by": L.name(c.confirmed_by_id) if c.confirmed_by_id else ""} for c in closes],
    }


def workbook(r):
    from .series import Book
    s = r["summary"]
    b = Book()
    b.sheet("Summary", ["Item", "Value"], [
        ["Sales person", r["name"]], ["Phone", r["phone"]], ["Period", r["period"]],
        ["Copies received from the store (counted and accepted)", s["copies_received"]], ["Copies returned to the store", s["copies_returned"]],
        ["Copies sold", s["copies_sold"]], ["Sales (school visits)", s["sales"]], ["Schools sold to", s["schools"]],
        ["Sales value (UGX)", s["value"]], ["Paid at the sale: cash (UGX)", s["cash_at_sale"]], ["Paid at the sale: mobile money (UGX)", s["momo_at_sale"]],
        ["Debt payments collected later: cash (UGX)", s["cash_later"]], ["Debt payments collected later: mobile money (UGX)", s["momo_later"]],
        ["Money collected in total (UGX)", s["collected"]], ["Cash handed to the store (UGX)", s["handed_to_store"]],
        [f"Commission at {s['commission_percent']:g}% of money collected (UGX)", s["commission"]],
        ["Copies with you now", s["holding_now"]], ["Cash with you now (UGX)", s["cash_held_now"]],
        ["Copies given to you, waiting for your count (lots)", s["waiting_count"]], ["Returns waiting for a count (lots)", s["returns_waiting"]],
        ["Counts that went to the owner", s["problems"]], ["Of which the owner has decided", s["decided"]],
        ["Schools owe on your sales now (UGX)", s["owed_by_schools_now"]], ["Of which overdue (UGX)", s["overdue_now"]],
    ], note=f"Sales report for {r['name']}: {r['period']}")
    b.sheet("By exam and class", ["Exam and class", "Schools", "Copies sold", "Value (UGX)", "Paid at sale (UGX)", "Still owed (UGX)"],
            [[x["exam"], x["schools"], x["copies"], x["value"], x["paid"], x["owes"]] for x in r["by_exam"]], total=True)
    b.sheet("By school", ["School", "Phone", "Sales", "Copies", "Value (UGX)", "Still owed (UGX)"],
            [[x["school"], x["phone"], x["sales"], x["copies"], x["value"], x["owes"]] for x in r["by_school"]], total=True)
    b.sheet("Each sale", ["Date", "School", "Exam", "Copies", "Price", "Value", "Paid", "How", "Reference", "Delivery note", "Serials", "Owes now", "Pay by"],
            [[x["date"], x["school"], x["exam"], x["copies"], x["price"], x["value"], x["paid"], x["method"], x["ref"], x["note_no"], x["serials"],
              x["owes_now"], x["due"] or ""] for x in r["sales"]], total=True)
    b.sheet("Debt payments collected", ["Date", "School", "Exam", "Amount (UGX)", "How", "Reference"],
            [[x["date"], x["school"], x["exam"], x["amount"], x["method"], x["ref"]] for x in r["payments"]], total=True)
    b.sheet("Copies in and out", ["Date", "Exam", "Received", "Returned", "Serials", "Given by / counted by", "How it was settled"],
            [[x["date"], x["exam"], x["received"], x["returned"], x["serials"], x["store"], x["how"]] for x in r["stock"]], total=True,
            note="Only copies both sides agreed on (or the owner decided).")
    b.sheet("Waiting to be settled", ["Date", "What", "Exam", "Started by", "Your count", "Other count", "Status"],
            [[x["date"], x["what"], x["exam"], x["by"], "" if x["yours"] is None else x["yours"], "" if x["theirs"] is None else x["theirs"],
              x["status"]] for x in r["waiting"]], note="Today, whatever the period.")
    b.sheet("Count problems", PROBLEM_HEAD, r["problems"],
            note="Counts that still didn't match after counting again, and what the owner or a manager decided.")
    b.sheet("Cash handed in", ["Date", "Amount (UGX)", "Received by"], [[x["date"], x["amount"], x["store"]] for x in r["cash"]], total=True)
    b.sheet("Schools that owe", ["School", "Phone", "Owes (UGX)", "Overdue (UGX)", "Oldest sale (days)", "Earliest pay-by date"],
            [[x["school"], x["phone"], x["owes"], x["overdue"], x["oldest_days"], x["due"] or ""] for x in r["owing"]], total=True,
            no_sum=Book.NO_SUM + ("Oldest sale (days)",))
    b.sheet("Day closes", ["Date", "Copies not matching", "Cash difference (UGX)", "Store's check", "Checked by"],
            [[x["date"], x["copies_gap"], x["cash_gap"], x["store"], x["by"]] for x in r["closes"]])
    return b.wb


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def sales_report_file(request):
    """?file=pdf (default) or ?file=xlsx, with ?from=&to= or ?period=all. The manager adds ?sales=ID."""
    from .pdf import pdf_response, workbook_pdf
    from .series import xlsx
    if is_boss(request):
        user = User.objects.filter(pk=request.query_params.get("sales"), role=User.Role.SALES).first()
        if not user or not Ledger().in_branch(user):
            return Response({"sales": "Choose a sales person of this branch."}, status=400)
    else:
        user = request.user
    start, end = period(request)
    r = sales_report(user, start, end, blind=not is_boss(request))
    wb = workbook(r)
    name = "".join(ch if ch.isalnum() else "-" for ch in r["name"]).strip("-")
    filename = f"sales-report-{name}-" + (f"{start or 'start'}-to-{end or timezone.localdate()}" if start or end else "all-time")
    if request.query_params.get("file") == "xlsx":
        return xlsx(wb, filename + ".xlsx")
    return pdf_response(workbook_pdf(wb, f"Sales report: {r['name']}", r["period"]), filename + ".pdf")
