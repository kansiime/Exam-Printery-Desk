"""A store keeper's report for a period: copies they counted from the printers, copies issued to each
sales person (and whether the sales person's count matched), returns, final counts, stock in the store,
cash received from sales people and handed to the manager, and day closes they checked. PDF or Excel.

Like the store screen it never shows how many copies were ordered or printed, and while a term exam is
closing its stock figures are hidden (the final count is blind). A store keeper gets their own report;
the manager picks any store keeper of the branch (?store=ID).
"""
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import User

from .models import LEVELS, DayClose, ExamSeries, LeftoverCount
from .notify import OWNER, STORE
from .permissions import is_boss, roles
from .sales_report import label, period
from .moves import PROBLEM_HEAD, count_problems, handed_text, issue_status, problem_rows, return_status, started_by
from .services import Ledger


def store_report(user, start, end, L=None, blind=False):
    """blind=True for the store keeper's own copy: classes in a final count are left out, because what they
    counted, issued and took back would add up to the number they must count without knowing."""
    L = L or Ledger()
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    name = lambda i: L.exams[i].name if i in L.exams else "Exam"  # noqa: E731

    def order(exam_id):
        e = L.exams.get(exam_id)
        return (e.series_id or 0, e.order_no, LEVELS.index(e.level) if e.level in LEVELS else 99, e.name) if e else (0, 0, 99, "")

    closing = set(ExamSeries.objects.filter(closing_started_at__isnull=False, closed_at__isnull=True).values_list("id", flat=True))
    in_final = {e.id for e in L.exams.values() if e.series_id in closing}
    left_out = in_final if blind else set()
    mine = lambda x: x.created_by_id == user.id and within(day(x.created_at)) and getattr(x, "exam_id", None) not in left_out  # noqa: E731
    counted = sorted((r for r in L.receipts if mine(r)), key=lambda r: r.created_at)
    # Copies this store keeper issued, or handed over for the owner or a manager.
    took = lambda x, *ids: user.id in ids and within(day(x.created_at)) and x.exam_id not in left_out  # noqa: E731
    issued = sorted((x for x in L.issues if took(x, x.created_by_id, x.handed_by_id)), key=lambda x: x.created_at)
    # Returns they recorded, or counted after the sales person handed them back; only agreed ones are back in stock.
    all_returns = sorted((x for x in list(L.returns) + list(L.pending_returns) if took(x, x.created_by_id, x.counted_by_id)),
                         key=lambda x: x.created_at)
    returned = [x for x in all_returns if x.accepted_at]
    returns_waiting = [x for x in all_returns if not x.accepted_at]
    cash_in = sorted((c for c in L.cash if mine(c)), key=lambda c: c.created_at)
    cash_out = sorted((h for h in L.handovers if mine(h)), key=lambda h: h.created_at)
    finals = sorted((c for c in LeftoverCount.objects.filter(created_by=user) if within(day(c.created_at))), key=lambda c: c.created_at)
    closes = [c for c in DayClose.objects.filter(confirmed_by=user).order_by("date") if within(c.date)]

    by_exam = {}
    for kind, rows in (("counted", counted), ("issued", issued), ("returned", returned)):
        for x in rows:
            r = by_exam.setdefault(x.exam_id, {"exam": name(x.exam_id), "counted": 0, "issued": 0, "returned": 0, "order": order(x.exam_id)})
            r[kind] += x.qty
    by_person = {}
    blank = lambda sid: by_person.setdefault(sid, {"name": L.name(sid), "issued": 0, "accepted": 0, "waiting": 0, "not_matching": 0,  # noqa: E731
                                                   "returned": 0, "returns_waiting": 0, "decided": 0})
    for x in issued:
        r = blank(x.sales_id)
        r["issued"] += x.qty
        r["accepted" if x.accepted_at else "waiting"] += x.qty
        r["not_matching"] += 1 if x.disputed else 0
        r["decided"] += 1 if x.resolved_at else 0
    for x in all_returns:
        r = blank(x.sales_id)
        if x.accepted_at:
            r["returned"] += x.qty
        else:
            r["returns_waiting"] += 1
        r["not_matching"] += 1 if x.disputed else 0
        r["decided"] += 1 if x.resolved_at else 0
    for x in returns_waiting:
        r = by_exam.setdefault(x.exam_id, {"exam": name(x.exam_id), "counted": 0, "issued": 0, "returned": 0, "order": order(x.exam_id)})
    for r in by_exam.values():
        r.setdefault("returns_waiting", 0)
    for x in returns_waiting:
        by_exam[x.exam_id]["returns_waiting"] += 1
    problems = count_problems(L, start, end, user)
    stock = []
    for e in sorted(L.exams.values(), key=lambda e: order(e.id)):
        if not L.receipt_for(e.id):
            continue
        st = L.exam_stats(e)
        hidden = blind and e.id in in_final
        if not hidden and st["in_store"] == 0 and st["with_sales"] == 0:
            continue
        stock.append({"exam": e.name, "in_store": None if hidden else st["in_store"], "with_sales": None if hidden else st["with_sales"],
                      "note": "Final count going on: count what is there" if hidden else ("Closed" if e.closed_at else "")})
    held = L.store_cash(user.id)
    return {
        "name": user.display_name, "phone": user.phone, "period": label(start, end),
        "left_out": sorted({L.exams[i].series.title for i in left_out if i in L.exams}),
        "summary": {
            "counted": sum(x.qty for x in counted), "count_jobs": len(counted),
            "issued": sum(x.qty for x in issued), "issues": len(issued),
            "accepted": sum(x.qty for x in issued if x.accepted_at), "waiting": sum(x.qty for x in issued if not x.accepted_at),
            "not_matching": sum(1 for x in issued if x.disputed), "returned": sum(x.qty for x in returned),
            "handed_for_boss": sum(x.qty for x in issued if x.created_by_id != user.id),
            "issues_to_hand": sum(1 for x in L.issues if not x.handed_at and not x.accepted_at and x.exam_id not in left_out),
            "returns_waiting": len(returns_waiting), "problems": len(problems),
            "problems_open": sum(1 for p in problems if not p["decided"]), "decided": sum(1 for p in problems if p["decided"]),
            "final_counts": len(finals), "final_not_matching": sum(1 for c in finals if c.counted != c.expected),
            "cash_received": sum(c.amount for c in cash_in), "cash_handed": sum(h.amount for h in cash_out),
            "cash_confirmed": sum(h.amount for h in cash_out if h.confirmed_at), "cash_unconfirmed": sum(h.amount for h in cash_out if not h.confirmed_at),
            "cash_held_now": held["held"], "closes_checked": len(closes), "closes_not_matching": sum(1 for c in closes if c.store_result == "mismatch"),
        },
        "by_exam": [{k: v for k, v in r.items() if k != "order"} for r in sorted(by_exam.values(), key=lambda r: r["order"])],
        "by_person": sorted(by_person.values(), key=lambda r: r["name"]),
        "counts": [{"date": day(r.created_at), "exam": name(r.exam_id), "qty": r.qty,
                    "serials": f"{r.serial_from}–{r.serial_to}" if r.serial_from is not None else ""} for r in counted],
        "issues": [{"date": day(x.created_at), "exam": name(x.exam_id), "to": L.name(x.sales_id), "qty": x.qty, "serials": x.serials or "",
                    "given_by": started_by(x, L),
                    "handed": handed_text(x, L),
                    "status": issue_status(x, blind=blind)} for x in issued],
        "returns": [{"date": day(x.created_at), "exam": name(x.exam_id), "from": L.name(x.sales_id),
                     # Before the store keeper counts a hand back, its number is the sales person's: never shown to the store.
                     "qty": x.qty if (x.counted_at or x.accepted_at or not blind) else None, "serials": x.serials or "",
                     "started": "Handed back by the sales person" if x.created_by_id == x.sales_id else "Recorded by the store",
                     "status": return_status(x, blind_store=blind)} for x in all_returns],
        "problems": problem_rows(problems, hide="store" if blind else None),
        "finals": [{"date": day(c.created_at), "exam": name(c.exam_id), "counted": c.counted,
                    "result": "Matches the records" if c.counted == c.expected else "Didn't match: the manager was told"} for c in finals],
        "stock": stock,
        "cash_in": [{"date": day(c.created_at), "from": L.name(c.sales_id), "amount": c.amount} for c in cash_in],
        "cash_out": [{"date": day(h.created_at), "amount": h.amount, "how": h.method + (f" · {h.ref}" if h.ref else ""),
                      "status": f"Confirmed by {L.name(h.confirmed_by_id)}" if h.confirmed_at else "Not confirmed yet"} for h in cash_out],
        "closes": [{"date": c.date, "sales": L.name(c.sales_id), "result": "Matches" if c.store_result == "match" else "Doesn't match",
                    "note": c.store_note} for c in closes],
    }


def workbook(r):
    from .series import Book
    s = r["summary"]
    b = Book()
    b.sheet("Summary", ["Item", "Value"], [
        ["Store keeper", r["name"]], ["Phone", r["phone"]], ["Period", r["period"]],
        ["Copies folded and counted from the printers", s["counted"]], ["Print jobs counted", s["count_jobs"]],
        ["Copies issued to sales people", s["issued"]], ["Issues made", s["issues"]],
        ["Issued copies the sales person counted and accepted", s["accepted"]], ["Issued copies still waiting for their count", s["waiting"]],
        ["Of these, copies you handed over for the owner or a manager", s["handed_for_boss"]],
        ["Issues where their count didn't match", s["not_matching"]], ["Copies returned by sales people (both counts agreed)", s["returned"]],
        ["Returns still waiting for a count", s["returns_waiting"]],
        ["Counts that went to the owner", s["problems"]], ["Of which the owner has decided", s["decided"]],
        ["Copies given by the owner or a manager, still to hand over (today)", s["issues_to_hand"]],
        ["Final counts at close of term", s["final_counts"]], ["Final counts that didn't match", s["final_not_matching"]],
        ["Cash received from sales people (UGX)", s["cash_received"]], ["Cash handed to the manager (UGX)", s["cash_handed"]],
        ["Of which confirmed by the manager (UGX)", s["cash_confirmed"]], ["Not confirmed yet (UGX)", s["cash_unconfirmed"]],
        ["Cash with you now (UGX)", s["cash_held_now"]], ["Day closes you checked", s["closes_checked"]],
        ["Day closes that didn't match", s["closes_not_matching"]],
    ], note=f"Store report for {r['name']}: {r['period']}" + (
        f". Left out until the final count is finished: {', '.join(r['left_out'])}" if r["left_out"] else ""))
    b.sheet("By exam and class", ["Exam and class", "Counted from printers", "Issued to sales people", "Returned", "Returns waiting"],
            [[x["exam"], x["counted"], x["issued"], x["returned"], x.get("returns_waiting", 0)] for x in r["by_exam"]], total=True)
    b.sheet("By sales person", ["Sales person", "Issued", "Counted and accepted", "Waiting for their count", "Returned",
                                "Returns waiting", "Counts that went to the owner", "Owner decided"],
            [[x["name"], x["issued"], x["accepted"], x["waiting"], x["returned"], x["returns_waiting"], x["not_matching"], x["decided"]]
             for x in r["by_person"]], total=True)
    b.sheet("Copies counted", ["Date", "Exam", "Copies counted", "Serial numbers"],
            [[x["date"], x["exam"], x["qty"], x["serials"]] for x in r["counts"]], total=True)
    b.sheet("Copies issued", ["Date", "Exam", "Issued to", "Copies", "Given by", "Handed over", "Serials", "Status"],
            [[x["date"], x["exam"], x["to"], x["qty"], x["given_by"], x["handed"], x["serials"], x["status"]] for x in r["issues"]], total=True)
    b.sheet("Returns", ["Date", "Exam", "From", "Copies", "How it started", "Serials", "Status"],
            [[x["date"], x["exam"], x["from"], "" if x["qty"] is None else x["qty"], x["started"], x["serials"], x["status"]] for x in r["returns"]],
            total=True, note="Copies are back in stock only once both counts agree (or the owner decides).")
    b.sheet("Count problems", PROBLEM_HEAD, r["problems"],
            note="Counts that still didn't match after counting again, and what the owner or a manager decided.")
    b.sheet("Final counts", ["Date", "Exam", "Copies left that you counted", "Result"],
            [[x["date"], x["exam"], x["counted"], x["result"]] for x in r["finals"]])
    b.sheet("Stock now", ["Exam", "In the store", "With sales people", "Note"],
            [[x["exam"], "" if x["in_store"] is None else x["in_store"], "" if x["with_sales"] is None else x["with_sales"], x["note"]]
             for x in r["stock"]], note="The whole store today, not only this period")
    b.sheet("Cash received", ["Date", "From", "Amount (UGX)"], [[x["date"], x["from"], x["amount"]] for x in r["cash_in"]], total=True)
    b.sheet("Cash to the manager", ["Date", "Amount (UGX)", "How", "Status"],
            [[x["date"], x["amount"], x["how"], x["status"]] for x in r["cash_out"]], total=True)
    b.sheet("Day closes checked", ["Date", "Sales person", "Result", "Note"], [[x["date"], x["sales"], x["result"], x["note"]] for x in r["closes"]])
    return b.wb


@api_view(["GET"])
@permission_classes([roles(OWNER, STORE)])
def store_report_file(request):
    """?file=pdf (default) or ?file=xlsx, with ?from=&to= or ?period=all. The manager adds ?store=ID."""
    from .pdf import pdf_response, workbook_pdf
    from .series import xlsx
    if is_boss(request):
        user = User.objects.filter(pk=request.query_params.get("store"), role=User.Role.STORE).first()
        if not user or not Ledger().in_branch(user):
            return Response({"store": "Choose a store keeper of this branch."}, status=400)
    else:
        user = request.user
    start, end = period(request)
    r = store_report(user, start, end, blind=not is_boss(request))
    wb = workbook(r)
    who = "".join(ch if ch.isalnum() else "-" for ch in r["name"]).strip("-")
    filename = f"store-report-{who}-" + (f"{start or 'start'}-to-{end or timezone.localdate()}" if start or end else "all-time")
    if request.query_params.get("file") == "xlsx":
        return xlsx(wb, filename + ".xlsx")
    return pdf_response(workbook_pdf(wb, f"Store report: {r['name']}", r["period"]), filename + ".pdf")
