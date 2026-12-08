"""How much was printed in a school term: term exams (BOT, MOT, EOT) by class, other print orders,
other copier jobs, by printer, copier and week, and paper.

Term exams count in their own term (BOT Term 2 2027 is Term 2 2027) whenever they were printed.
Everything else counts by the date it was printed, inside the term's dates.
"""
from collections import defaultdict
from datetime import date, timedelta

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import LEVELS, ExamSeries, Level, PaperIssue, SchoolTerm
from .permissions import OWNER, roles
from .services import Ledger

LABEL = dict(Level.choices)
KINDS = ["BOT", "MOT", "EOT", "OTH"]
KIND_HEAD = {"BOT": "BOT", "MOT": "MOT", "EOT": "EOT", "OTH": "Other exams"}
DEFAULT = {1: ((1, 1), (4, 30)), 2: ((5, 1), (8, 31)), 3: ((9, 1), (12, 31))}


def term_dates(year, term):
    t = SchoolTerm.objects.filter(year=year, term=term).first()
    if t:
        return t.starts, t.ends, True
    (m1, d1), (m2, d2) = DEFAULT[term]
    return date(year, m1, d1), date(year, m2, d2), False


def term_of(d, year_terms):
    for (y, t), (a, b) in year_terms.items():
        if a <= d <= b:
            return y, t
    return None


def day(dt):
    return timezone.localtime(dt).date()


def blank():
    return {"jobs": 0, "copies": 0, "pages": 0, "sheets": 0, "spoilt": 0}


def add(acc, copies=0, pages=0, sheets=0, spoilt=0):
    acc["jobs"] += 1
    acc["copies"] += copies
    acc["pages"] += pages
    acc["sheets"] += sheets
    acc["spoilt"] += spoilt


def term_printing(year, term, L=None):
    L = L or Ledger()
    starts, ends, set_ = term_dates(year, term)
    series = {s.id: s for s in ExamSeries.objects.filter(year=year, term=term)}
    in_dates = lambda dt: starts <= day(dt) <= ends  # noqa: E731

    totals = {"term_exams": blank(), "other_orders": blank(), "other_jobs": blank()}
    by_class = defaultdict(lambda: {k: 0 for k in KINDS} | {"copies": 0, "pages": 0, "sheets": 0, "ordered": 0})
    by_series = {sid: {"id": sid, "title": s.title, "kind": s.kind, "orders": set(), "ordered": 0, **blank()} for sid, s in series.items()}
    others = defaultdict(lambda: {"ordered": 0, **blank(), "last": None})
    jobs_other = []
    by_printer = defaultdict(blank)
    by_machine = defaultdict(blank)
    by_week = defaultdict(blank)

    for e in L.exams.values():
        if e.series_id in series:
            row = by_class[e.level]
            row["ordered"] += e.ordered_qty
            by_series[e.series_id]["ordered"] += e.ordered_qty
            by_series[e.series_id]["orders"].add(e.order_no)

    for p in L.prints:
        e = L.exams.get(p.exam_id)
        if not e or not p.done_at:
            continue
        is_term_exam = e.series_id in series
        if not is_term_exam and (e.series_id or not in_dates(p.done_at)):
            continue  # another term's exam, or printed outside this term
        pages = p.meter_pages or 0
        sheets = round(pages / (e.sides or 1))
        copies = p.qty or 0
        add(totals["term_exams" if is_term_exam else "other_orders"], copies, pages, sheets, p.spoilt)
        if is_term_exam:
            s = series[e.series_id]
            row = by_class[e.level]
            row[s.kind] += copies
            row["copies"] += copies
            row["pages"] += pages
            row["sheets"] += sheets
            add(by_series[s.id], copies, pages, sheets, p.spoilt)
        else:
            o = others[e.id]
            o.update(name=e.name, pages_per_copy=e.pages)
            o["ordered"] = e.ordered_qty
            add(o, copies, pages, sheets, p.spoilt)
            o["last"] = max(o["last"] or p.done_at, p.done_at)
        for acc in (by_printer[L.name(p.created_by_id)], by_machine[p.machine or "Copier"],
                    by_week[day(p.done_at) - timedelta(days=day(p.done_at).weekday())]):
            add(acc, copies, pages, sheets, p.spoilt)

    for o in L.others:
        if not in_dates(o.created_at):
            continue
        pages = o.meter_after - o.meter_before
        add(totals["other_jobs"], 0, pages, pages, 0)
        jobs_other.append({"date": o.created_at, "what": o.description, "machine": o.machine, "by": L.name(o.created_by_id), "pages": pages})
        for acc in (by_printer[L.name(o.created_by_id)], by_machine[o.machine or "Copier"],
                    by_week[day(o.created_at) - timedelta(days=day(o.created_at).weekday())]):
            add(acc, 0, pages, pages, 0)

    all_ = blank()
    for t in totals.values():
        for k in all_:
            all_[k] += t[k]
    paper_given = sum(x.sheets for x in PaperIssue.objects.all() if in_dates(x.created_at))
    classes = [{"level": lv, "label": LABEL[lv], **by_class[lv]} for lv in LEVELS if lv in by_class]
    if "" in by_class:
        classes.append({"level": "", "label": "Other", **by_class[""]})
    named = lambda d: sorted(({"name": k, **v} for k, v in d.items()), key=lambda r: -r["pages"])  # noqa: E731
    return {
        "year": year, "term": term, "title": f"Term {term} {year}", "starts": starts, "ends": ends, "dates_set": set_,
        "totals": {**totals, "all": all_},
        "by_class": classes,
        "by_exam": [{**{k: v for k, v in r.items() if k != "orders"}, "orders": len(r["orders"])}
                    for r in sorted(by_series.values(), key=lambda r: KINDS.index(r["kind"]) if r["kind"] in KINDS else 9)],
        "other_orders": sorted(({"exam": k, **v} for k, v in others.items()), key=lambda r: r["last"]),
        "other_jobs": sorted(jobs_other, key=lambda r: r["date"]),
        "by_printer": named(by_printer), "by_machine": named(by_machine),
        "by_week": [{"week": k, **v} for k, v in sorted(by_week.items())],
        "paper": {"given": paper_given, "used": all_["sheets"], "difference": paper_given - all_["sheets"]},
    }


def terms_with_data(L):
    """Every (year, term) that has a term exam or printing, newest first."""
    found = {(s.year, s.term) for s in ExamSeries.objects.all()}
    stamps = [p.done_at for p in L.prints if p.done_at] + [o.created_at for o in L.others]
    years = {day(x).year for x in stamps}
    spans = {(y, t): term_dates(y, t)[:2] for y in years for t in (1, 2, 3)}
    for x in stamps:
        hit = term_of(day(x), spans)
        if hit:
            found.add(hit)
    today = timezone.localdate()
    current = term_of(today, {(today.year, t): term_dates(today.year, t)[:2] for t in (1, 2, 3)})
    if current:
        found.add(current)
    return sorted(found, reverse=True)


def pick(request, L):
    try:
        y, t = int(request.query_params.get("year")), int(request.query_params.get("term"))
        assert t in (1, 2, 3) and 2000 <= y <= 2100
        return y, t
    except (TypeError, ValueError, AssertionError):
        terms = terms_with_data(L)
        today = timezone.localdate()
        return terms[0] if terms else (today.year, 1)


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def printing_report(request):
    """?year=2027&term=1. Without them: the latest term with printing."""
    L = Ledger()
    y, t = pick(request, L)
    return Response({**term_printing(y, t, L), "terms": [{"year": a, "term": b, "title": f"Term {b} {a}"} for a, b in terms_with_data(L)]})


@api_view(["GET", "POST"])
@permission_classes([roles(OWNER)])
def term_dates_view(request):
    """GET ?year=: the three terms' dates. POST {year, term, starts, ends} sets one term's dates."""
    if request.method == "GET":
        y = int(request.query_params.get("year") or timezone.localdate().year)
        return Response([{"year": y, "term": t, **dict(zip(("starts", "ends", "set"), term_dates(y, t)))} for t in (1, 2, 3)])
    from datetime import datetime
    try:
        y, t = int(request.data.get("year")), int(request.data.get("term"))
        a = datetime.strptime(str(request.data.get("starts")), "%Y-%m-%d").date()
        b = datetime.strptime(str(request.data.get("ends")), "%Y-%m-%d").date()
        assert t in (1, 2, 3) and a <= b
    except (TypeError, ValueError, AssertionError):
        return Response({"detail": "Give the year, the term and its first and last day (the first before the last)."}, status=400)
    for other in (1, 2, 3):
        if other != t:
            oa, ob = term_dates(y, other)[:2]
            if a <= ob and oa <= b:
                return Response({"detail": f"These dates overlap Term {other} {y} ({oa:%d %b} – {ob:%d %b}). Change that term first."}, status=400)
    SchoolTerm.objects.update_or_create(year=y, term=t, defaults={"starts": a, "ends": b, "created_by": request.user})
    return Response({"year": y, "term": t, "starts": a, "ends": b, "set": True})


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def printing_excel(request):
    from .series import Book, xlsx
    L = Ledger()
    y, t = pick(request, L)
    r = term_printing(y, t, L)
    b = Book()
    tot = r["totals"]
    when = f"{r['starts']:%d %b %Y} to {r['ends']:%d %b %Y}" + ("" if r["dates_set"] else " (usual dates: set the real ones on the Printed screen)")
    b.sheet("Summary", ["Printing", "Jobs", "Copies printed", "Pages printed (meter)", "Sheets of paper", "Spoilt sheets"],
            [["Term exams (BOT, MOT, EOT, other exams by class)", *[tot["term_exams"][k] for k in ("jobs", "copies", "pages", "sheets", "spoilt")]],
             ["Other print orders", *[tot["other_orders"][k] for k in ("jobs", "copies", "pages", "sheets", "spoilt")]],
             ["Other copier jobs", *[tot["other_jobs"][k] for k in ("jobs", "copies", "pages", "sheets", "spoilt")]]],
            total=True, note=f"Everything printed in {r['title']}: {when}")
    b.sheet("By class", ["Class", "Copies ordered"] + [f"{KIND_HEAD[k]} copies printed" for k in KINDS] + ["Total copies printed", "Pages printed", "Sheets of paper"],
            [[c["label"], c["ordered"]] + [c[k] for k in KINDS] + [c["copies"], c["pages"], c["sheets"]] for c in r["by_class"]],
            total=True, note=f"Term exams of {r['title']}, class by class")
    b.sheet("By exam", ["Exam", "Orders", "Copies ordered", "Copies printed", "Printing jobs", "Pages printed", "Sheets of paper", "Spoilt sheets"],
            [[x["title"], x["orders"], x["ordered"], x["copies"], x["jobs"], x["pages"], x["sheets"], x["spoilt"]] for x in r["by_exam"]],
            total=True, no_sum=Book.NO_SUM)
    b.sheet("Other print orders", ["Print order", "Last printed", "Pages per copy", "Copies ordered", "Copies printed", "Pages printed", "Sheets of paper", "Spoilt sheets"],
            [[x["name"], timezone.localtime(x["last"]).strftime("%d %b %Y"), x["pages_per_copy"], x["ordered"], x["copies"], x["pages"], x["sheets"], x["spoilt"]]
             for x in r["other_orders"]], total=True, no_sum=Book.NO_SUM + ("Pages per copy",),
            note="Print orders that aren't term exams, printed during the term")
    b.sheet("Other copier jobs", ["Date", "Job", "Copier", "Done by", "Pages"],
            [[timezone.localtime(x["date"]).strftime("%d %b %Y"), x["what"], x["machine"], x["by"], x["pages"]] for x in r["other_jobs"]], total=True,
            note="Non-exam work on the copiers during the term")
    for key, title, head in [("by_printer", "By printer", "Printer"), ("by_machine", "By copier", "Copier")]:
        b.sheet(title, [head, "Jobs", "Copies printed", "Pages printed", "Sheets of paper", "Spoilt sheets"],
                [[x["name"], x["jobs"], x["copies"], x["pages"], x["sheets"], x["spoilt"]] for x in r[key]], total=True)
    b.sheet("By week", ["Week starting", "Jobs", "Copies printed", "Pages printed", "Sheets of paper", "Spoilt sheets"],
            [[x["week"].strftime("%d %b %Y"), x["jobs"], x["copies"], x["pages"], x["sheets"], x["spoilt"]] for x in r["by_week"]], total=True)
    p = r["paper"]
    b.sheet("Paper", ["Item", "Sheets"], [["Paper given to the printers", p["given"]], ["Sheets used (copier meter)", p["used"]],
                                         ["Difference (given minus used)", p["difference"]]], note=f"Paper in {r['title']}")
    every = []
    for a, c in terms_with_data(L):
        x = term_printing(a, c, L)["totals"]
        every.append([f"Term {c} {a}", x["term_exams"]["copies"], x["other_orders"]["copies"], x["all"]["copies"], x["all"]["pages"], x["all"]["sheets"]])
    b.sheet("Every term", ["Term", "Term exam copies", "Other copies", "All copies printed", "Pages printed", "Sheets of paper"], every[::-1],
            total=True, note="Each term side by side")
    return xlsx(b.wb, f"printed-term-{t}-{y}.xlsx", request, f"Printed in {r['title']}", when)
