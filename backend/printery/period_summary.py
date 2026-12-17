"""What moved in a period, for everyone: copies printed, counted, issued, returned and sold, with the money, one row
per class. Extra orders of the same class are added together. Each person sees their own part: the printer what
they printed, the store keeper what they counted, issued and took back, a sales person what they received, returned
and sold. The owner and managers see the whole branch, and each sales person. On screen, PDF or Excel."""
import re
from collections import defaultdict

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User

from .models import LEVELS
from .permissions import is_boss, role_of
from .sales_report import label, period
from .services import Ledger

EXTRA = re.compile(r" \((order|more copies) \d+\)$")

COLUMNS = {
    "owner": [("ordered", "Ordered"), ("printed", "Printed"), ("counted", "Counted in store"), ("issued", "Issued to sales people"),
              ("returned", "Returned"), ("sold", "Sold"), ("value", "Sales value (UGX)"), ("collected", "Collected (UGX)")],
    "store": [("counted", "Counted from printers"), ("issued", "Issued to sales people"), ("returned", "Returned to the store")],
    "sales": [("received", "Received"), ("returned", "Returned"), ("sold", "Sold"), ("value", "Sales value (UGX)"), ("collected", "Collected (UGX)")],
    "printer": [("printed", "Copies printed"), ("spoilt", "Spoilt")],
}
PEOPLE = [("issued", "Issued to them"), ("returned", "Returned"), ("sold", "Sold"), ("value", "Sales value (UGX)"), ("collected", "Collected (UGX)")]


def class_of(e):
    """One key and label per class: extra orders of the same class count as one."""
    name = EXTRA.sub("", e.name)
    key = (e.series_id, e.level) if e.series_id else ("x", name)
    order = (-(e.series_id or 0), LEVELS.index(e.level) if e.level in LEVELS else 99, name)
    return key, name, order


def period_summary(user, start, end, role=None):
    L = Ledger()
    role = role or ("owner" if user.role in (User.Role.OWNER, User.Role.MANAGER) or user.is_superuser else user.role)
    day = lambda dt: timezone.localtime(dt).date() if dt else None  # noqa: E731
    within = lambda d: d is not None and (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    rows, people = {}, {}

    def add(exam_id, k, n):
        e = L.exams.get(exam_id)
        if not e or not n:
            return
        key, name, order = class_of(e)
        r = rows.setdefault(key, {"name": name, "order": order, **{c: 0 for c, _ in COLUMNS[role]}})
        if k in r:
            r[k] += n

    def person(sid, k, n):
        if role == "owner" and n:
            p = people.setdefault(sid, {"name": L.name(sid), **{c: 0 for c, _ in PEOPLE}})
            p[k] += n

    me = user.id
    for e in L.exams.values():
        if role == "owner" and within(day(e.created_at)):
            add(e.id, "ordered", e.ordered_qty)
    for p in L.prints:
        if p.done_at and within(day(p.done_at)) and (role == "owner" or p.created_by_id == me):
            add(p.exam_id, "printed", p.qty or 0)
            add(p.exam_id, "spoilt", p.spoilt or 0)
    for r in L.receipts:
        if within(day(r.created_at)) and (role == "owner" or (role == "store" and r.created_by_id == me)):
            add(r.exam_id, "counted", r.qty)
    for x in L.issues:
        if role == "sales":
            if x.sales_id == me and x.accepted_at and within(day(x.accepted_at)):
                add(x.exam_id, "received", x.qty)
        elif within(day(x.created_at)) and (role == "owner" or (role == "store" and me in (x.created_by_id, x.handed_by_id))):
            add(x.exam_id, "issued", x.qty)
            person(x.sales_id, "issued", x.qty)
    for x in L.returns:  # only returns both counts agreed on
        when = day(x.accepted_at or x.created_at)
        if within(when) and (role == "owner" or (role == "sales" and x.sales_id == me)
                             or (role == "store" and me in (x.created_by_id, x.counted_by_id))):
            add(x.exam_id, "returned", x.qty)
            person(x.sales_id, "returned", x.qty)
    visit_exam = {v.id: v for v in L.visits}
    for v in L.visits:
        if within(v.date) and (role == "owner" or (role == "sales" and v.sales_id == me)):
            add(v.exam_id, "sold", v.copies)
            add(v.exam_id, "value", L.visit_value(v))
            add(v.exam_id, "collected", v.paid)
            person(v.sales_id, "sold", v.copies)
            person(v.sales_id, "value", L.visit_value(v))
            person(v.sales_id, "collected", v.paid)
    for p in L.payments:  # debts paid later count as money collected on the day they were paid
        v = visit_exam.get(p.visit_id)
        if v and within(day(p.created_at)) and (role == "owner" or (role == "sales" and v.sales_id == me)):
            add(v.exam_id, "collected", p.amount)
            person(v.sales_id, "collected", p.amount)
    orders, levels = (order_rows(L, within, day) if role == "owner" else ([], []))
    cols = COLUMNS[role]
    out = sorted(rows.values(), key=lambda r: r["order"])
    out = [{k: v for k, v in r.items() if k != "order"} for r in out if any(r[c] for c, _ in cols)]
    return {
        "name": user.display_name, "role": role, "period": label(start, end), "from": start, "to": end,
        "columns": [{"key": c, "label": t} for c, t in cols],
        "rows": out, "totals": {c: sum(r[c] for r in out) for c, _ in cols},
        "people_columns": [{"key": c, "label": t} for c, t in PEOPLE] if role == "owner" else [],
        "people": sorted(people.values(), key=lambda p: (-p["sold"], p["name"])),
        "orders": orders, "order_levels": levels,
    }


SHORT = {"B": "Baby", "M": "Middle", "T": "Top"}


def order_rows(L, within, day):
    """Every print order placed in the period, one row each, with the copies per class. A term exam ordered eight
    times shows eight rows (oldest first), so the owner sees each request and its date; the total row adds them up."""
    groups = {}
    for e in sorted(L.exams.values(), key=lambda x: x.created_at):
        if not within(day(e.created_at)):
            continue
        base = EXTRA.sub("", e.name)
        title = base.rsplit(" · ", 1)[0] if e.level else base
        key = (e.series_id, e.order_no) if e.series_id else ("x", e.id)
        g = groups.setdefault(key, {"date": day(e.created_at), "exam": title, "no": e.order_no if e.series_id else 1,
                                    "by": L.name(e.created_by_id) if e.created_by_id else "", "levels": defaultdict(int),
                                    "total": 0, "printed": 0, "counted": 0})
        g["levels"][e.level or "other"] += e.ordered_qty
        g["total"] += e.ordered_qty
        p, rc = L.print_for(e.id), L.receipt_for(e.id)
        g["printed"] += (p.qty or 0) if p else 0
        g["counted"] += rc.qty if rc else 0
    used = [lv for lv in reversed(LEVELS) if any(g["levels"].get(lv) for g in groups.values())]
    if any(g["levels"].get("other") for g in groups.values()):
        used.append("other")
    rows = []
    for g in sorted(groups.values(), key=lambda g: (g["date"], g["exam"], g["no"])):
        rows.append({"date": g["date"], "exam": g["exam"], "order": f"Order {g['no']}", "by": g["by"],
                     "levels": {lv: g["levels"].get(lv, 0) for lv in used}, "total": g["total"],
                     "printed": g["printed"], "counted": g["counted"]})
    names = [{"key": lv, "label": "Other" if lv == "other" else SHORT.get(lv, f"P.{lv[1:]}" if lv.startswith("P") else lv)} for lv in used]
    return rows, names


def workbook(r):
    from .series import Book
    b = Book()
    if r.get("orders"):
        lv = r["order_levels"]
        exams = sorted({o["exam"] for o in r["orders"]})
        one = len(exams) == 1  # one term exam: name it once above the table instead of on every row
        n = len(r["orders"])
        b.sheet("Print orders", ["Date ordered"] + ([] if one else ["Exam"]) + ["Order", "Ordered by"] + [x["label"] for x in lv]
                + ["Total copies", "Printed", "Counted in store"],
                [[o["date"].strftime("%d %b %Y")] + ([] if one else [o["exam"]]) + [o["order"], o["by"]] + [o["levels"][x["key"]] or "" for x in lv]
                 + [o["total"], o["printed"], o["counted"]] for o in r["orders"]], total=True,
                note=(f"{exams[0]}: " if one else "") + f"{n} print order{'s' if n != 1 else ''} from {r['period']}, oldest first. "
                     "Each row is one request for printing, with the copies asked for per class. The Total row adds them up.")
    head = ["Exam and class"] + [c["label"] for c in r["columns"]]
    b.sheet("By class", head, [[x["name"]] + [x[c["key"]] for c in r["columns"]] for x in r["rows"]], total=True,
            note=f"{r['name']}: {r['period']}. Extra orders of the same class are added together.")
    if r["people_columns"] and r["people"]:
        b.sheet("By sales person", ["Sales person"] + [c["label"] for c in r["people_columns"]],
                [[p["name"]] + [p[c["key"]] for c in r["people_columns"]] for p in r["people"]], total=True)
    return b.wb


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def period_summary_view(request):
    """?from=&to= (or ?period=all); ?file=pdf or ?file=xlsx to download."""
    from .pdf import pdf_response, workbook_pdf
    from .series import xlsx
    start, end = period(request)
    role = "owner" if is_boss(request) else role_of(request)
    if role not in COLUMNS:
        return Response({"detail": "No summary for this account."}, status=403)
    r = period_summary(request.user, start, end, role)
    f = request.query_params.get("file")
    if f in ("pdf", "xlsx"):
        wb = workbook(r)
        who = "".join(ch if ch.isalnum() else "-" for ch in r["name"]).strip("-")
        filename = f"summary-{who}-" + (f"{start or 'start'}-to-{end or timezone.localdate()}" if start or end else "all-time")
        if f == "xlsx":
            return xlsx(wb, filename + ".xlsx")
        title = "Printing, stock and sales summary" if role == "owner" else f"My summary: {r['name']}"
        return pdf_response(workbook_pdf(wb, title, f"{r['period']} · prepared for {r['name']}"), filename + ".pdf")
    return Response(r)
