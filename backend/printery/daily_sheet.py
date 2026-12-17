"""The day-by-day sheet, like the one kept on paper: classes down the side, one column for every date something
happened, then the total, the price per copy and the amount. One sheet each for what was ordered, printed, counted in
the store, given to sales people, sold and returned. Extra orders of the same class are added together.

Each person sees their own part: the printer what they printed, the store keeper what was counted, given out and taken
back, a sales person what they received, handed back and sold. The owner and managers see everything."""
from collections import defaultdict
from datetime import date

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import ExamSeries
from .period_summary import class_of
from .permissions import PRINTER, SALES, STORE, is_boss, role_of
from .reports import period
from .sales_report import label
from .services import Ledger

MEASURES = {
    "ordered": ("Ordered", "Copies ordered for printing, on the day each order was placed."),
    "printed": ("Printed", "Copies printed, on the day the printer finished each job."),
    "counted": ("Counted in store", "Copies the store keeper counted in from the printer, on the day they were counted."),
    "issued": ("Given to sales people", "Copies the store gave to sales people, on the day they were given out."),
    "received": ("Received", "Copies you received from the store, on the day your count matched."),
    "returned": ("Returned", "Copies handed back to the store, on the day both counts agreed."),
    "sold": ("Sold", "Copies sold to schools, on the day of each visit. Amount is what schools were charged."),
}
FOR_ROLE = {"owner": ["ordered", "printed", "counted", "issued", "sold", "returned"], PRINTER: ["printed"],
            STORE: ["counted", "issued", "returned"], SALES: ["received", "sold", "returned"]}
SPLIT = 12  # date columns per sheet in a file, so a printed page stays readable


def role(request):
    return "owner" if is_boss(request) else role_of(request)


def entries(L, measure, who, me):
    """(exam, date, copies, amount or None) for one measure, kept to what this person may see."""
    day = lambda dt: timezone.localtime(dt).date() if dt else None  # noqa: E731
    if measure == "ordered":
        return [(e, day(e.created_at), e.ordered_qty, None) for e in L.exams.values()]
    if measure == "printed":
        return [(p.exam_id, day(p.done_at), p.qty or 0, None) for p in L.prints
                if p.done_at and (who != PRINTER or p.created_by_id == me)]
    if measure == "counted":
        return [(r.exam_id, day(r.created_at), r.qty, None) for r in L.receipts]
    if measure == "issued":
        return [(x.exam_id, day(x.created_at), x.qty, None) for x in L.issues]
    if measure == "received":
        return [(x.exam_id, day(x.accepted_at), x.qty, None) for x in L.issues if x.accepted_at and x.sales_id == me]
    if measure == "returned":
        return [(x.exam_id, day(x.accepted_at or x.created_at), x.qty, None) for x in L.returns if who != SALES or x.sales_id == me]
    if measure == "sold":
        return [(v.exam_id, v.date, v.copies, L.visit_value(v)) for v in L.visits if who != SALES or v.sales_id == me]
    return []


def grid(L, measure, who, me, series_id, start, end):
    rows, dates = {}, set()
    for exam, d, n, amount in entries(L, measure, who, me):
        e = exam if not isinstance(exam, int) else L.exams.get(exam)
        if not e or not n or d is None or (series_id and e.series_id != series_id):
            continue
        if (start and d < start) or (end and d > end):
            continue
        key, name, order = class_of(e)
        r = rows.setdefault(key, {"name": name, "order": order, "days": defaultdict(int), "total": 0, "price": e.price, "amount": 0})
        r["days"][d] += n
        r["total"] += n
        r["amount"] += amount if amount is not None else n * e.price
        dates.add(d)
    dates = sorted(dates)
    out = sorted(rows.values(), key=lambda r: r["order"])
    return {
        "measure": measure, "title": MEASURES[measure][0], "note": MEASURES[measure][1],
        "dates": [d.isoformat() for d in dates],
        "rows": [{"name": r["name"], "days": [r["days"].get(d, 0) for d in dates], "total": r["total"], "price": r["price"],
                  "amount": r["amount"]} for r in out],
        "totals": {"days": [sum(r["days"].get(d, 0) for r in out) for d in dates], "total": sum(r["total"] for r in out),
                   "amount": sum(r["amount"] for r in out)},
    }


def short(name, series):
    """With one term exam chosen, the row is just the class ('P.4'), as on paper."""
    return name.split(" · ", 1)[1] if series and " · " in name else name


def workbook(sheets, series_title, period_label):
    from .series import Book
    b = Book()
    for g in sheets:
        dates = g["dates"]
        chunks = [dates[i:i + SPLIT] for i in range(0, len(dates), SPLIT)] or [[]]
        for k, chunk in enumerate(chunks):
            last = k == len(chunks) - 1
            lo = k * SPLIT
            fmt = lambda iso: date.fromisoformat(iso).strftime("%d %b")  # noqa: E731
            head = ["Class"] + [fmt(d) for d in chunk] + (["Total copies", "Price per copy (UGX)", "Amount (UGX)"] if last else [])
            body = [[short(r["name"], series_title)] + r["days"][lo:lo + len(chunk)] + ([r["total"], r["price"], r["amount"]] if last else [])
                    for r in g["rows"]]
            if not body:
                continue
            title = g["title"] if len(chunks) == 1 else f"{g['title']} {k + 1} of {len(chunks)}"
            b.sheet(title, head, body, total=True, no_sum={"Price per copy (UGX)"},
                    note=(f"{series_title}: " if series_title else "") + f"{g['note']} {period_label}."
                         + ("" if last else " Continued on the next sheet, where the totals are."))
    if not b.wb.worksheets[0].max_row > 1:
        b.sheet("Nothing yet", ["Class"], [], note=f"Nothing recorded {period_label}.")
    return b.wb


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def daily_sheet(request):
    """?measure=sold&series=ID (or all)&from=&to=; ?file=pdf|xlsx for every measure this person may see."""
    who = role(request)
    allowed = FOR_ROLE.get(who)
    if not allowed:
        return Response({"detail": "No day-by-day sheet for this account."}, status=403)
    start, end = period(request)
    sid = request.query_params.get("series")
    series = ExamSeries.objects.filter(pk=sid).first() if sid and sid.isdigit() else None
    L = Ledger()
    plabel = label(start, end)
    if request.query_params.get("file") in ("pdf", "xlsx"):
        from .series import xlsx
        sheets = [grid(L, m, who, request.user.id, series.id if series else None, start, end) for m in allowed]
        title = series.title if series else ""
        wb = workbook(sheets, title, plabel)
        name = (series.title if series else "all-exams").replace(" ", "-")
        return xlsx(wb, f"day-by-day-{name}.xlsx", request, f"Day by day: {title or 'all exams'}", plabel)
    measure = request.query_params.get("measure") if request.query_params.get("measure") in allowed else allowed[0]
    g = grid(L, measure, who, request.user.id, series.id if series else None, start, end)
    for r in g["rows"]:
        r["name"] = short(r["name"], series)
    choices, seen = [], defaultdict(int)
    for x in ExamSeries.objects.order_by("year", "term", "created_at"):  # same names get "(2)", "(3)" in the order made
        seen[x.title] += 1
        choices.append({"id": x.id, "title": x.title + (f" ({seen[x.title]})" if seen[x.title] > 1 else "")})
    choices.reverse()
    return Response({**g, "measures": [{"key": m, "label": MEASURES[m][0]} for m in allowed], "series": choices,
                     "series_id": series.id if series else None, "period": plabel})
