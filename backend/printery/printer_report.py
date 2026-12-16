"""A printer's report for a period: every print job they did with the copier meter before and after, the pages
per copy the meter comes to (it must be a whole number), extra pages, spoilt sheets, other copier work, jobs not finished,
paper used, and any gap or overlap in the meter next to their jobs. PDF or Excel.

It never shows what the store counted: the store counts blind and the printer's figure stays the printer's own.
A printer gets their own report; the manager picks any printer of the branch (?printer=ID).
"""
from collections import defaultdict

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import User

from .models import LEVELS
from .notify import OWNER, PRINTER
from .permissions import is_boss, roles
from .sales_report import label, period
from .services import Ledger, meter_check


def printer_report(user, start, end, L=None):
    L = L or Ledger()
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    clock = lambda dt: timezone.localtime(dt).strftime("%d %b %Y %H:%M") if dt else ""  # noqa: E731

    def order(exam_id):
        e = L.exams.get(exam_id)
        return (e.series_id or 0, e.order_no, LEVELS.index(e.level) if e.level in LEVELS else 99, e.name) if e else (0, 0, 99, "")

    runs = sorted((p for p in L.prints if p.created_by_id == user.id and within(day(p.started_at))), key=lambda p: p.started_at)
    others = sorted((o for o in L.others if o.created_by_id == user.id and within(day(o.created_at))), key=lambda o: o.created_at)

    jobs, by_exam, by_machine, by_day = [], {}, {}, defaultdict(lambda: {"jobs": 0, "copies": 0, "pages": 0})
    sheets_used = 0.0
    for p in runs:
        e = L.exams.get(p.exam_id)
        name = e.name if e else "Exam"
        sides = (e.sides or 1) if e else 1
        done = bool(p.done_at and p.meter_pages is not None)
        meter = p.meter_pages if done else None
        m = meter_check(e, p) if e else {"per_copy": None, "pages": None, "expected": None, "extra": None, "problem": "", "level": ""}
        pages, expected, extra = m["pages"] or 0, m["expected"], m["extra"]
        if done and expected is None:
            expected, extra = meter, 0
        flag = ""
        if not done:
            flag = "Not finished"
        elif m["problem"]:
            flag = (f"{extra:,} extra pages (about {extra // max(pages, 1):,} copies)" if e.pages and extra > 0
                    else f"{m['per_copy']} pages per copy is not a whole number: more may have been printed than posted" if not e.pages
                    else "Meter counted fewer pages than the copies need")
        if done and (not p.photo_before or not p.photo_after):
            flag = (flag + "; " if flag else "") + f"Meter photo missing ({'before' if not p.photo_before else 'after'})"
        jobs.append({"started": clock(p.started_at), "finished": clock(p.done_at), "exam": name, "machine": p.machine,
                     "copies": p.qty if done else None, "pages_per_copy": m["per_copy"], "sides": "Both" if sides == 2 else "One",
                     "meter_before": p.meter_before, "meter_after": p.meter_after, "meter_pages": meter, "expected": expected,
                     "extra": extra, "spoilt": p.spoilt, "flag": flag or "OK"})
        if not done:
            continue
        sheets = meter / sides
        sheets_used += sheets
        r = by_exam.setdefault(p.exam_id, {"exam": name, "jobs": 0, "copies": 0, "meter_pages": 0, "expected": 0, "extra": 0,
                                           "spoilt": 0, "order": order(p.exam_id)})
        m = by_machine.setdefault(p.machine, {"machine": p.machine, "jobs": 0, "copies": 0, "meter_pages": 0, "extra": 0})
        for target in (r, m):
            target["jobs"] += 1
            target["copies"] += p.qty or 0
            target["meter_pages"] += meter
            target["extra"] += extra
        r["expected"] += expected
        r["spoilt"] += p.spoilt
        d = by_day[day(p.done_at)]
        d["jobs"] += 1
        d["copies"] += p.qty or 0
        d["pages"] += meter
    other_rows = []
    for o in others:
        pages = o.meter_after - o.meter_before
        sheets_used += pages
        other_rows.append({"date": day(o.created_at), "what": o.description, "machine": o.machine, "meter_before": o.meter_before,
                           "meter_after": o.meter_after, "pages": pages,
                           "photos": "Both" if o.photo_before and o.photo_after else "Missing"})
        m = by_machine.setdefault(o.machine, {"machine": o.machine, "jobs": 0, "copies": 0, "meter_pages": 0, "extra": 0})
        m["jobs"] += 1
        m["meter_pages"] += pages
        d = by_day[day(o.created_at)]
        d["jobs"] += 1
        d["pages"] += pages

    # Meter gaps and overlaps next to this printer's jobs (all jobs on the copier, so a gap after their job shows).
    mine = {("p", p.id) for p in runs} | {("o", o.id) for o in others}
    events = defaultdict(list)
    for p in L.prints:
        if p.meter_before is None:
            continue
        e = L.exams.get(p.exam_id)
        events[p.machine].append((p.meter_before, p.meter_after, e.name if e else "Exam", ("p", p.id), p.created_by_id))
    for o in L.others:
        events[o.machine].append((o.meter_before, o.meter_after, f"Other: {o.description}", ("o", o.id), o.created_by_id))
    gaps = []
    for machine, evs in events.items():
        evs.sort(key=lambda x: x[0])
        for prev, cur in zip(evs, evs[1:]):
            if prev[1] is None or (prev[3] not in mine and cur[3] not in mine):
                continue
            if cur[0] != prev[1]:
                gaps.append({"machine": machine, "after": f"{prev[2]} ({L.name(prev[4])})", "before": f"{cur[2]} ({L.name(cur[4])})",
                             "meter": f"{prev[1]:,} → {cur[0]:,}",
                             "problem": f"{cur[0] - prev[1]:,} pages with no record" if cur[0] > prev[1] else "Readings overlap: one is wrong"})

    finished = [j for j in jobs if j["copies"] is not None]
    paper_given = sum(p.sheets for p in L.paper if within(day(p.created_at)))
    return {
        "name": user.display_name, "phone": user.phone, "period": label(start, end),
        "summary": {
            "jobs": len(jobs), "finished": len(finished), "unfinished": len(jobs) - len(finished),
            "copies": sum(j["copies"] for j in finished), "meter_pages": sum(j["meter_pages"] for j in finished),
            "expected": sum(j["expected"] or 0 for j in finished), "extra": sum(max(j["extra"] or 0, 0) for j in finished),
            "not_whole": sum(1 for j in finished if "not a whole number" in j["flag"]),
            "spoilt": sum(j["spoilt"] for j in finished), "flagged": sum(1 for j in jobs if j["flag"] != "OK"),
            "other_jobs": len(other_rows), "other_pages": sum(o["pages"] for o in other_rows),
            "sheets_used": round(sheets_used), "paper_given": paper_given, "paper_left_branch": L.paper_stats()["left"],
            "gaps": sum(1 for g in gaps if "no record" in g["problem"]), "overlaps": sum(1 for g in gaps if "overlap" in g["problem"]),
        },
        "jobs": jobs,
        "by_exam": [{k: v for k, v in r.items() if k != "order"} for r in sorted(by_exam.values(), key=lambda r: r["order"])],
        "by_machine": sorted(by_machine.values(), key=lambda r: r["machine"]),
        "by_day": [{"date": d, **v} for d, v in sorted(by_day.items())],
        "others": other_rows,
        "gaps": gaps,
    }


def workbook(r):
    from .series import Book
    s = r["summary"]
    b = Book()
    b.sheet("Summary", ["Item", "Value"], [
        ["Printer", r["name"]], ["Phone", r["phone"]], ["Period", r["period"]],
        ["Print jobs started", s["jobs"]], ["Finished", s["finished"]], ["Not finished", s["unfinished"]],
        ["Copies printed", s["copies"]], ["Pages the copier meter counted", s["meter_pages"]],
        ["Pages the copies and spoilt sheets need", s["expected"]], ["Extra pages (meter above what is needed)", s["extra"]],
        ["Jobs that don't come to a whole number of pages per copy", s["not_whole"]],
        ["Spoilt sheets", s["spoilt"]], ["Jobs with a problem", s["flagged"]],
        ["Other copier jobs", s["other_jobs"]], ["Pages on other copier jobs", s["other_pages"]],
        ["Paper sheets used (about)", s["sheets_used"]], ["Paper given to the branch in this period (sheets)", s["paper_given"]],
        ["Paper the branch should have left now (sheets)", s["paper_left_branch"]],
        ["Meter gaps next to your jobs", s["gaps"]], ["Meter readings that overlap", s["overlaps"]],
    ], note=f"Printer report for {r['name']}: {r['period']}")
    b.sheet("Print jobs", ["Started", "Finished", "Exam", "Copier", "Meter before", "Meter after", "Meter pages", "Copies",
                           "Pages per copy", "Extra pages", "Spoilt", "Check"],
            [[j["started"], j["finished"], j["exam"], j["machine"], j["meter_before"], "" if j["meter_after"] is None else j["meter_after"],
              "" if j["meter_pages"] is None else j["meter_pages"], "" if j["copies"] is None else j["copies"],
              "" if j["pages_per_copy"] is None else j["pages_per_copy"], "" if j["extra"] is None else j["extra"], j["spoilt"], j["flag"]]
             for j in r["jobs"]], total=True,
            note="Pages per copy = (meter pages − spoilt sheets × sides) ÷ copies. It must be a whole number: if not, more was printed than posted")
    b.sheet("By exam and class", ["Exam and class", "Jobs", "Copies", "Meter pages", "Pages needed", "Extra pages", "Spoilt"],
            [[x["exam"], x["jobs"], x["copies"], x["meter_pages"], x["expected"], x["extra"], x["spoilt"]] for x in r["by_exam"]], total=True)
    b.sheet("By copier", ["Copier", "Jobs", "Copies", "Meter pages", "Extra pages"],
            [[x["machine"], x["jobs"], x["copies"], x["meter_pages"], x["extra"]] for x in r["by_machine"]], total=True)
    b.sheet("By day", ["Date", "Jobs", "Copies", "Meter pages"], [[x["date"], x["jobs"], x["copies"], x["pages"]] for x in r["by_day"]], total=True)
    b.sheet("Other copier jobs", ["Date", "What", "Copier", "Meter before", "Meter after", "Pages", "Photos"],
            [[x["date"], x["what"], x["machine"], x["meter_before"], x["meter_after"], x["pages"], x["photos"]] for x in r["others"]],
            total=True)
    b.sheet("Meter gaps", ["Copier", "After", "Before", "Meter", "Problem"],
            [[g["machine"], g["after"], g["before"], g["meter"], g["problem"]] for g in r["gaps"]],
            note="Every page on the meter must belong to a recorded job")
    return b.wb


@api_view(["GET"])
@permission_classes([roles(OWNER, PRINTER)])
def printer_report_file(request):
    """?file=pdf (default) or ?file=xlsx, with ?from=&to= or ?period=all. The manager adds ?printer=ID."""
    from .pdf import pdf_response, workbook_pdf
    from .series import xlsx
    if is_boss(request):
        user = User.objects.filter(pk=request.query_params.get("printer"), role=User.Role.PRINTER).first()
        if not user or not Ledger().in_branch(user):
            return Response({"printer": "Choose a printer of this branch."}, status=400)
    else:
        user = request.user
    start, end = period(request)
    r = printer_report(user, start, end)
    wb = workbook(r)
    who = "".join(ch if ch.isalnum() else "-" for ch in r["name"]).strip("-")
    filename = f"printer-report-{who}-" + (f"{start or 'start'}-to-{end or timezone.localdate()}" if start or end else "all-time")
    if request.query_params.get("file") == "xlsx":
        return xlsx(wb, filename + ".xlsx")
    return pdf_response(workbook_pdf(wb, f"Printer report: {r['name']}", r["period"]), filename + ".pdf")
