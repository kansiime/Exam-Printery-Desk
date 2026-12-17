"""A manager's report for a period, as PDF or Excel. A branch manager answers for the whole branch, so it has two parts:

1. The branch: money (sales, collected, costs, commission, profit, debts), where the cash is (with sales people, with
   the store, handed to the manager and confirmed or not), copies printed and sold, one line for every member of staff,
   and the problems the system's checks find today.
2. What the manager did: exams ordered, paper given, cash confirmed, expenses, discounts decided, stock counts, school
   checks, records cancelled (with the reason), mistakes dismissed, debt payments and notes, and term exams closed.

A branch manager gets their own. The super admin gets their own (for the branch chosen at the top of the screen, or
every branch, with a sheet comparing branches), or any manager's with ?manager=ID.
"""
from collections import defaultdict

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import Branch, User

from .branching import ALL, scope, use_branch
from .models import CANCELLABLE, CopyRequest, CorrectionRequest, DebtNote, ExamSeries, Expense, OwnerHandover, SchoolCheck, StockCount, Visit
from .notify import OWNER
from .permissions import is_admin, roles
from .moves import PROBLEM_HEAD, count_problems, handed_text, issue_status, problem_rows
from .printer_report import printer_report
from .reports import build_report
from .sales_report import label, period, sales_report
from .services import audit
from .store_report import store_report

KIND_NAMES = {"exam": "Exam order", "print": "Print job", "other": "Other copier job", "receipt": "Store count", "issue": "Copies issued",
              "return": "Copies returned", "visit": "Sale", "payment": "Debt payment", "cash": "Cash to the store",
              "handover": "Cash to the manager", "paper": "Paper given", "count": "Stock count", "check": "School check",
              "expense": "Expense"}


def describe(x):
    """A cancelled record in plain words."""
    exam = getattr(getattr(x, "exam", None), "name", "")
    if hasattr(x, "school") and hasattr(x, "copies"):
        return f"{x.copies:,} copies of {exam} to {x.school.name}"
    if hasattr(x, "reams"):
        return f"{x.reams} reams"
    if hasattr(x, "ordered_qty"):
        return f"{x.name} ({x.ordered_qty:,} copies)"
    if hasattr(x, "description"):
        return x.description
    parts = [exam] if exam else []
    if getattr(x, "qty", None) is not None:
        parts.append(f"{x.qty:,} copies")
    if getattr(x, "amount", None) is not None:
        parts.append(f"UGX {x.amount:,}")
    return " · ".join(parts) or f"No. {x.pk}"


def manager_report(user, start, end):
    r = build_report(start, end)
    L = r["ledger"]
    t = r["totals"]
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    in_period = lambda dt: dt is not None and within(day(dt))  # noqa: E731

    # ---- the branch ----
    printed = sum(p.qty or 0 for p in L.prints if p.done_at and in_period(p.done_at))
    handovers = [h for h in L.handovers if in_period(h.created_at)]
    sc = L.store_cash()
    with_sales = sum(L.sales_stats(u.id)["cash_held"] for u in L.sales_people())
    branch_now = {"debts": t["debt"], "cash_with_sales": with_sales, "cash_with_store": sc["held"],
                  "waiting_confirmation": sc["unconfirmed"],
                  "overdue": sum(L.visit_debt(v) for v in L.visits if v.due and v.due < timezone.localdate()),
                  "discounts_waiting": sum(1 for v in L.visits if v.price_status == Visit.PriceStatus.PENDING),
                  "mistakes_reported": CorrectionRequest.objects.filter(resolved_at__isnull=True).count()}

    staff = []
    for u in L.staff(User.Role.SALES):
        s = sales_report(u, start, end, L)["summary"]
        staff.append({"name": u.display_name, "role": "Sales person",
                      "did": f"Sold {s['copies_sold']:,} copies worth {s['value']:,}, collected {s['collected']:,}",
                      "holds": f"{s['holding_now']:,} copies, cash {s['cash_held_now']:,}",
                      "watch": "; ".join(x for x in (
                          f"Schools owe {s['owed_by_schools_now']:,}" + (f" ({s['overdue_now']:,} overdue)" if s["overdue_now"] else ""),
                          f"{s['waiting_count']} lot{'s' if s['waiting_count'] != 1 else ''} not yet counted" if s["waiting_count"] else "",
                          f"{s['problems'] - s['decided']} count{'s' if s['problems'] - s['decided'] != 1 else ''} waiting for you" if s["problems"] - s["decided"] else "") if x)})
    for u in L.staff(User.Role.STORE):
        s = store_report(u, start, end, L)["summary"]
        staff.append({"name": u.display_name, "role": "Store keeper",
                      "did": f"Counted {s['counted']:,}, issued {s['issued']:,}, took back {s['returned']:,} copies; cash in {s['cash_received']:,}",
                      "holds": f"Cash {s['cash_held_now']:,}",
                      "watch": "; ".join(x for x in (f"{s['problems_open']} count{'s' if s['problems_open'] != 1 else ''} waiting for you" if s["problems_open"] else "",
                                                     f"{s['returns_waiting']} return{'s' if s['returns_waiting'] != 1 else ''} not yet agreed" if s["returns_waiting"] else "",
                                                     f"{s['cash_unconfirmed']:,} handed, not confirmed" if s["cash_unconfirmed"] else "") if x)})
    for u in L.staff(User.Role.PRINTER):
        s = printer_report(u, start, end, L)["summary"]
        staff.append({"name": u.display_name, "role": "Printer",
                      "did": f"{s['finished']} jobs, {s['copies']:,} copies, {s['meter_pages']:,} meter pages",
                      "holds": "",
                      "watch": "; ".join(x for x in (f"{s['extra']:,} extra pages" if s["extra"] else "",
                                                     f"{s['gaps']} meter gaps" if s["gaps"] else "",
                                                     f"{s['unfinished']} jobs not finished" if s["unfinished"] else "") if x)})

    problems = [{"level": "Serious" if f["level"] == "bad" else "Check", "text": f["text"]} for f in audit(L)["findings"]]
    count_rows = count_problems(L, start, end)
    i_decided = [*(("Store count vs printer", r) for r in L.receipts if r.resolved_by_id == user.id and in_period(r.resolved_at)),
                 *(("Copies issued", x) for x in L.issues if x.resolved_by_id == user.id and in_period(x.resolved_at)),
                 *(("Copies returned", x) for x in list(L.returns) + list(L.pending_returns) if x.resolved_by_id == user.id and in_period(x.resolved_at))]
    gave = sorted((x for x in L.issues if x.created_by_id == user.id and in_period(x.created_at)), key=lambda x: x.created_at)

    branches = []
    if scope() == ALL:
        for b in Branch.objects.order_by("name"):
            with use_branch(b.id):
                bt = build_report(start, end)["totals"]
            branches.append({"branch": b.name, **{k: bt[k] for k in ("copies", "value", "collected", "costs", "commission", "profit", "debt")}})

    # ---- what this person did ----
    ordered = sorted((e for e in L.exams.values() if e.created_by_id == user.id and in_period(e.created_at)), key=lambda e: e.created_at)
    paper = [p for p in L.paper if p.created_by_id == user.id and in_period(p.created_at)]
    confirmed = [h for h in L.handovers if h.confirmed_by_id == user.id and in_period(h.confirmed_at)]
    expenses = sorted((x for x in r["expenses"] if x.created_by_id == user.id), key=lambda x: x.date)
    discounts = sorted((v for v in L.visits if v.price_decided_by_id == user.id and within(v.date)), key=lambda v: v.date)
    counts = list(StockCount.objects.filter(created_by=user).prefetch_related("items"))
    counts = [c for c in counts if in_period(c.created_at)]
    checks = [c for c in SchoolCheck.objects.filter(created_by=user).select_related("school") if in_period(c.created_at)]
    cancelled = []
    for kind, model in CANCELLABLE.items():
        for x in model.all_objects.filter(cancelled_by=user):
            if in_period(x.cancelled_at):
                cancelled.append({"date": day(x.cancelled_at), "what": KIND_NAMES.get(kind, kind.title()), "record": describe(x), "reason": x.cancel_reason})
    cancelled.sort(key=lambda c: c["date"])
    dismissed = [h for h in CorrectionRequest.history.filter(history_user=user, resolution="dismissed") if in_period(h.resolved_at)]
    dismissed = list({h.id: h for h in dismissed}.values())
    visit_by_id = {v.id: v for v in L.visits}
    payments = [p for p in L.payments if p.created_by_id == user.id and in_period(p.created_at)]
    notes = [n for n in DebtNote.objects.filter(created_by=user).select_related("school") if in_period(n.created_at)]
    closes = []
    for s in ExamSeries.objects.all():
        if s.closing_started_by_id == user.id and in_period(s.closing_started_at):
            closes.append({"date": day(s.closing_started_at), "exam": s.title, "action": "Started closing"})
        if s.closed_by_id == user.id and in_period(s.closed_at):
            closes.append({"date": day(s.closed_at), "exam": s.title, "action": "Closed" + (f": {s.close_note}" if s.close_note else "")})
    closes.sort(key=lambda c: c["date"])
    from .copy_requests import class_name
    decided = [q for q in CopyRequest.objects.filter(decided_by=user).select_related("exam", "exam__series", "created_by")
               if in_period(q.decided_at)]

    def count_result(c):
        bad = [i for i in c.items.all() if i.counted != i.expected]
        paper_off = c.paper_counted is not None and c.paper_expected is not None and c.paper_counted != c.paper_expected
        if not bad and not paper_off:
            return "Everything matched"
        parts = [f"{L.exams[i.exam_id].name if i.exam_id in L.exams else 'Exam'}: counted {i.counted:,}, records {i.expected:,}" for i in bad]
        if paper_off:
            parts.append(f"Paper: counted {c.paper_counted:,}, records {c.paper_expected:,}")
        return "; ".join(parts)

    by_cat = defaultdict(int)
    for x in expenses:
        by_cat[x.get_category_display()] += x.amount
    return {
        "name": user.display_name, "role": "Super admin" if user.is_superuser or user.role == User.Role.OWNER else "Branch manager",
        "branch": ("All branches" if scope() == ALL else getattr(Branch.objects.filter(pk=scope()).first(), "name", "")),
        "period": label(start, end),
        "branch_totals": {**t, "printed": printed, "handed_to_manager": sum(h.amount for h in handovers),
                          "confirmed_in_period": sum(h.amount for h in handovers if h.confirmed_at)},
        "branch_now": branch_now,
        "sales_people": r["sales"], "exams": r["exams"], "top_schools": r["top_schools"], "slow_payers": r["slow_payers"],
        "costs": r["expenses_by_category"],
        "staff": staff, "problems": problems, "branches": branches,
        "count_problems": problem_rows(count_rows), "count_open": sum(1 for p in count_rows if not p["decided"]), "count_total": len(count_rows),
        "mine": {
            "ordered": [{"date": day(e.created_at), "exam": e.name, "copies": e.ordered_qty, "price": e.price} for e in ordered],
            "paper": [{"date": day(p.created_at), "reams": p.reams, "sheets": p.sheets} for p in paper],
            "confirmed": [{"date": day(h.confirmed_at), "from": L.name(h.created_by_id), "amount": h.amount,
                           "how": h.method + (f" · {h.ref}" if h.ref else "")} for h in confirmed],
            "expenses": [{"date": x.date, "category": x.get_category_display(), "amount": x.amount, "exam": x.exam.name if x.exam else "",
                          "note": x.note} for x in expenses],
            "expenses_by_category": [{"category": k, "amount": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])],
            "discounts": [{"date": v.date, "school": v.school.name, "sales": L.name(v.sales_id), "copies": v.copies,
                           "set_price": v.exam.price, "asked": v.price, "decision": v.get_price_status_display(),
                           "given_away": (v.exam.price - v.price) * v.copies if v.price_status == Visit.PriceStatus.APPROVED else 0,
                           "reason": v.price_reason} for v in discounts],
            "counts": [{"date": day(c.created_at), "result": count_result(c)} for c in counts],
            "checks": [{"date": day(c.created_at), "school": c.school.name if c.school else c.school_name, "kind": c.get_kind_display(),
                        "result": c.get_result_display() if c.result else "", "note": c.note} for c in checks],
            "cancelled": cancelled,
            "dismissed": [{"date": day(h.resolved_at), "by": L.name(h.created_by_id), "reason": h.reason} for h in dismissed],
            "payments": [{"date": day(p.created_at), "school": visit_by_id[p.visit_id].school.name if p.visit_id in visit_by_id else "",
                          "amount": p.amount, "how": p.get_method_display() + (f" · {p.momo_id}" if p.momo_id else "")} for p in payments],
            "notes": [{"date": day(n.created_at), "school": n.school.name, "text": n.text,
                       "promise": f"{n.promised_amount:,} by {n.promised_date:%d %b %Y}" if n.promised_amount and n.promised_date else ""}
                      for n in notes],
            "closes": closes,
            "decided": [{"date": day(x.resolved_at), "what": what, "exam": L.exams[x.exam_id].name if x.exam_id in L.exams else "Exam",
                         "who": (L.name(x.sales_id) if hasattr(x, "sales_id") else L.name(x.created_by_id)), "decision": x.resolution}
                        for what, x in sorted(i_decided, key=lambda t: t[1].resolved_at)],
            "gave": [{"date": day(x.created_at), "exam": L.exams[x.exam_id].name if x.exam_id in L.exams else "Exam", "to": L.name(x.sales_id),
                      "copies": x.qty, "handed": handed_text(x, L),
                      "status": issue_status(x)} for x in gave],
            "requests": [{"date": day(q.decided_at), "by": q.created_by.display_name if q.created_by else "", "exam": class_name(q.exam),
                          "asked": q.qty, "approved": q.approved_qty or 0, "decision": q.get_status_display(), "note": q.decision_note,
                          "schools": q.schools} for q in sorted(decided, key=lambda q: q.decided_at)],
        },
    }


def workbook(r):
    from .series import Book
    t, now, m = r["branch_totals"], r["branch_now"], r["mine"]
    b = Book()
    b.sheet("Summary", ["Item", "Value"], [
        ["Name", r["name"]], ["Role", r["role"]], ["Branch", r["branch"]], ["Period", r["period"]],
        ["THE BRANCH IN THIS PERIOD", ""],
        ["Copies printed", t["printed"]], ["Copies sold", t["copies"]], ["Schools sold to", t["schools"]],
        ["Value of sales (UGX)", t["value"]], ["Money collected (UGX)", t["collected"]], ["Costs (UGX)", t["costs"]],
        ["Sales commission (UGX)", t["commission"]], ["Profit (UGX)", t["profit"]],
        ["Cash the store handed to the manager (UGX)", t["handed_to_manager"]], ["Of which confirmed (UGX)", t["confirmed_in_period"]],
        ["THE BRANCH TODAY", ""],
        ["Schools owe (UGX)", now["debts"]], ["Of which overdue (UGX)", now["overdue"]],
        ["Cash with sales people (UGX)", now["cash_with_sales"]], ["Cash with the store (UGX)", now["cash_with_store"]],
        ["Cash handed to the manager, not confirmed yet (UGX)", now["waiting_confirmation"]],
        ["Discounts waiting for a decision", now["discounts_waiting"]], ["Mistakes reported, not dealt with", now["mistakes_reported"]],
        ["Problems the checks find", len(r["problems"])],
        ["Counts that went to the owner in this period", r["count_total"]], ["Of which still waiting for a decision", r["count_open"]],
        ["WHAT YOU DID", ""],
        ["Exams ordered", len(m["ordered"])], ["Copies ordered", sum(x["copies"] for x in m["ordered"])],
        ["Paper given (reams)", sum(x["reams"] for x in m["paper"])],
        ["Cash you confirmed (UGX)", sum(x["amount"] for x in m["confirmed"])],
        ["Expenses you recorded (UGX)", sum(x["amount"] for x in m["expenses"])],
        ["Discounts you decided", len(m["discounts"])], ["Value given away in discounts (UGX)", sum(x["given_away"] for x in m["discounts"])],
        ["Stock counts you did", len(m["counts"])], ["School checks you did", len(m["checks"])],
        ["Records you cancelled", len(m["cancelled"])], ["Reported mistakes you dismissed", len(m["dismissed"])],
        ["Debt payments you recorded (UGX)", sum(x["amount"] for x in m["payments"])], ["Debt notes you wrote", len(m["notes"])],
        ["Term exams you closed or started closing", len(m["closes"])],
        ["Counts you decided", len(m["decided"])],
        ["Copies you gave to sales people", sum(x["copies"] for x in m["gave"])],
        ["Requests for more copies you decided", len(m["requests"])],
        ["Copies you approved from requests", sum(x["approved"] for x in m["requests"])],
    ], note=f"Manager's report for {r['name']} ({r['branch']}): {r['period']}")
    if r["branches"]:
        b.sheet("By branch", ["Branch", "Copies sold", "Value (UGX)", "Collected (UGX)", "Costs (UGX)", "Commission (UGX)", "Profit (UGX)",
                              "Schools owe now (UGX)"],
                [[x["branch"], x["copies"], x["value"], x["collected"], x["costs"], x["commission"], x["profit"], x["debt"]]
                 for x in r["branches"]], total=True)
    b.sheet("Staff", ["Name", "Job", "In this period", "Holding now", "Watch"],
            [[x["name"], x["role"], x["did"], x["holds"], x["watch"]] for x in r["staff"]])
    b.sheet("Problems found", ["How serious", "Problem"], [[x["level"], x["text"]] for x in r["problems"]],
            note="What the system's checks find today. Each one should be explained or fixed.")
    b.sheet("Count problems", PROBLEM_HEAD, r["count_problems"],
            note="Counts in the branch that still didn't match after counting again (store vs printer, copies issued, copies returned).")
    b.sheet("Sales people", ["Sales person", "Schools", "Copies sold", "Value (UGX)", "Collected (UGX)", "Commission (UGX)",
                             "Schools owe now (UGX)", "Overdue (UGX)"],
            [[x["name"], x["schools"], x["sold"], x["value"], x["collected"], x["commission"], x["open_debt"], x["overdue_debt"]]
             for x in r["sales_people"]], total=True)
    b.sheet("Exams", ["Exam", "Copies sold", "Value (UGX)", "Collected (UGX)", "Schools owe (UGX)", "Costs (UGX)", "Profit (UGX)"],
            [[x["name"], x["sold"], x["value"], x["collected"], x["debt"], x["costs"], x["profit"]] for x in r["exams"]], total=True)
    b.sheet("Costs", ["Type", "Amount (UGX)"], [[x["category"], x["amount"]] for x in r["costs"]], total=True)
    b.sheet("Schools that owe most", ["School", "Phone", "Owes (UGX)", "Oldest debt (days)", "Overdue"],
            [[x["name"], x["phone"], x["debt"], x["oldest_debt_days"], "Yes" if x["overdue"] else ""] for x in r["slow_payers"]],
            no_sum=Book.NO_SUM + ("Oldest debt (days)",))
    b.sheet("Exams you ordered", ["Date", "Exam", "Copies", "Price (UGX)"],
            [[x["date"], x["exam"], x["copies"], x["price"]] for x in m["ordered"]], total=True)
    b.sheet("Paper you gave", ["Date", "Reams", "Sheets"], [[x["date"], x["reams"], x["sheets"]] for x in m["paper"]], total=True)
    b.sheet("Cash you confirmed", ["Date", "From", "Amount (UGX)", "How"],
            [[x["date"], x["from"], x["amount"], x["how"]] for x in m["confirmed"]], total=True)
    b.sheet("Expenses you recorded", ["Date", "Type", "Amount (UGX)", "Exam", "Note"],
            [[x["date"], x["category"], x["amount"], x["exam"], x["note"]] for x in m["expenses"]], total=True)
    b.sheet("Discounts you decided", ["Date", "School", "Sales person", "Copies", "Set price", "Asked", "Decision", "Given away (UGX)", "Reason"],
            [[x["date"], x["school"], x["sales"], x["copies"], x["set_price"], x["asked"], x["decision"], x["given_away"], x["reason"]]
             for x in m["discounts"]], total=True, no_sum=Book.NO_SUM + ("Set price", "Asked"))
    b.sheet("Stock counts you did", ["Date", "Result"], [[x["date"], x["result"]] for x in m["counts"]])
    b.sheet("School checks you did", ["Date", "School", "Check", "Result", "Note"],
            [[x["date"], x["school"], x["kind"], x["result"], x["note"]] for x in m["checks"]])
    b.sheet("Records you cancelled", ["Date", "What", "Record", "Reason"],
            [[x["date"], x["what"], x["record"], x["reason"]] for x in m["cancelled"]])
    b.sheet("Mistakes you dismissed", ["Date", "Reported by", "What they said"], [[x["date"], x["by"], x["reason"]] for x in m["dismissed"]])
    b.sheet("Debt payments you recorded", ["Date", "School", "Amount (UGX)", "How"],
            [[x["date"], x["school"], x["amount"], x["how"]] for x in m["payments"]], total=True)
    b.sheet("Debt notes you wrote", ["Date", "School", "Note", "Promise"], [[x["date"], x["school"], x["text"], x["promise"]] for x in m["notes"]])
    b.sheet("Copy requests you decided", ["Date", "Asked by", "Exam and class", "For schools", "Asked", "Approved", "Decision", "Your note"],
            [[x["date"], x["by"], x["exam"], x["schools"], x["asked"], x["approved"], x["decision"], x["note"]] for x in m["requests"]],
            total=True)
    b.sheet("Copies you gave", ["Date", "Exam", "To", "Copies", "Handed over", "Status"],
            [[x["date"], x["exam"], x["to"], x["copies"], x["handed"], x["status"]] for x in m["gave"]], total=True)
    b.sheet("Counts you decided", ["Date", "What", "Exam", "Who", "Your decision"],
            [[x["date"], x["what"], x["exam"], x["who"], x["decision"]] for x in m["decided"]])
    b.sheet("Term exams you closed", ["Date", "Exam", "What you did"], [[x["date"], x["exam"], x["action"]] for x in m["closes"]])
    return b.wb


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def manager_report_file(request):
    """?file=pdf (default) or ?file=xlsx, with ?from=&to= or ?period=all. The super admin may add ?manager=ID."""
    from .pdf import pdf_response, workbook_pdf
    from .series import xlsx
    start, end = period(request)
    picked = request.query_params.get("manager")
    if picked and is_admin(request):
        user = User.objects.filter(pk=picked, role=User.Role.MANAGER).first()
        if not user:
            return Response({"manager": "Choose a branch manager."}, status=400)
        with use_branch(user.branch_id):
            r = manager_report(user, start, end)
    else:
        r = manager_report(request.user, start, end)
    wb = workbook(r)
    who = "".join(ch if ch.isalnum() else "-" for ch in r["name"]).strip("-")
    filename = f"manager-report-{who}-" + (f"{start or 'start'}-to-{end or timezone.localdate()}" if start or end else "all-time")
    if request.query_params.get("file") == "xlsx":
        return xlsx(wb, filename + ".xlsx")
    return pdf_response(workbook_pdf(wb, f"Manager's report: {r['name']}", f"{r['branch']} · {r['period']}"), filename + ".pdf")
