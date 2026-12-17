"""More reports for the owner's report library: debts by age, stock on hand, the school list and invoices.
Each is an Excel download, or a PDF with ?file=pdf."""
from collections import defaultdict

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes

from .invoices import invoice_list
from .permissions import OWNER, PRINTER, SALES, STORE, is_boss, roles
from .reports import period
from .sales_report import label
from .series import Book, xlsx
from .services import Ledger

AGES = [(30, "0–30 days"), (60, "31–60 days"), (90, "61–90 days"), (None, "Over 90 days")]


def age_bucket(days):
    for i, (top, _) in enumerate(AGES):
        if top is None or days <= top:
            return i
    return len(AGES) - 1


def mine(request):
    """The sales person's own id when a sales person asks (their reports cover only their own schools), else None."""
    return None if is_boss(request) else request.user.id


def stamp():
    return f"as of {timezone.localtime():%d %b %Y %H:%M}"


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def debts_report(request):
    """What schools owe today, by how old the debt is: per school, per sales person and each unpaid invoice.
    A sales person gets only the schools they sold to."""
    L = Ledger()
    today = timezone.localdate()
    me = mine(request)
    unpaid = [i for i in invoice_list(L, [v for v in L.visits if me is None or v.sales_id == me]) if i["balance"] > 0]
    phones = {v.school_id: v.school for v in L.visits}
    schools, people = {}, {}
    for i in unpaid:
        days = (today - i["date"]).days
        b = age_bucket(days)
        s = schools.setdefault(i["school_id"], {"name": i["school"], "sales": set(), "owed": 0, "ages": [0] * len(AGES),
                                                 "overdue": 0, "oldest": i["date"], "invoices": 0})
        s["sales"].add(i["sales"])
        s["owed"] += i["balance"]
        s["ages"][b] += i["balance"]
        s["invoices"] += 1
        s["oldest"] = min(s["oldest"], i["date"])
        if i["status"] == "overdue":
            s["overdue"] += i["balance"]
        p = people.setdefault(i["sales_id"], {"name": i["sales"], "schools": set(), "owed": 0, "ages": [0] * len(AGES), "overdue": 0})
        p["schools"].add(i["school_id"])
        p["owed"] += i["balance"]
        p["ages"][b] += i["balance"]
        if i["status"] == "overdue":
            p["overdue"] += i["balance"]
    last_paid = defaultdict(lambda: None)
    by_visit = {v.id: v for v in L.visits}
    for pay in L.payments:
        v = by_visit.get(pay.visit_id)
        if v:
            d = timezone.localtime(pay.created_at).date()
            if last_paid[v.school_id] is None or d > last_paid[v.school_id]:
                last_paid[v.school_id] = d
    ages = [a for _, a in AGES]
    b = Book()
    rows = sorted(schools.items(), key=lambda kv: -kv[1]["owed"])
    b.sheet("Schools that owe", ["School", "District", "Phone", "Sold by", "Unpaid invoices", "Owes (UGX)"] + ages
            + ["Overdue (UGX)", "Oldest unpaid", "Last payment"],
            [[s["name"], phones[k].district, phones[k].phone, ", ".join(sorted(s["sales"])), s["invoices"], s["owed"], *s["ages"],
              s["overdue"], s["oldest"].strftime("%d %b %Y"), last_paid[k].strftime("%d %b %Y") if last_paid[k] else "Never"]
             for k, s in rows], total=True,
            note=f"Every school that owes money, {stamp()}. Ages count from the day the exams were given. "
                 "Overdue means the date the school promised to pay has passed.")
    if me is None:
        b.sheet("By sales person", ["Sales person", "Schools owing", "Owed (UGX)"] + ages + ["Overdue (UGX)"],
                [[p["name"], len(p["schools"]), p["owed"], *p["ages"], p["overdue"]] for p in sorted(people.values(), key=lambda p: -p["owed"])],
                total=True, note="Money still owed by the schools each sales person served.")
    b.sheet("Unpaid invoices", ["Invoice", "Date", "Days old", "School", "Sales person", "Classes", "Total (UGX)", "Paid (UGX)",
                                "Balance (UGX)", "Pay by", "Overdue"],
            [[i["number"], i["date"].strftime("%d %b %Y"), (today - i["date"]).days, i["school"], i["sales"], i["classes"], i["total"],
              i["paid"], i["balance"], i["due"].strftime("%d %b %Y") if i["due"] else "", "Yes" if i["status"] == "overdue" else ""]
             for i in sorted(unpaid, key=lambda i: i["date"])], total=True, no_sum={"Invoice", "Date", "Days old", "Pay by"},
            note="Oldest first.")
    who = "" if me is None else f" to {request.user.display_name}"
    return xlsx(b.wb, f"debts-{today}.xlsx", request, "Debts by age", f"What schools owe{who}, {stamp()}")


@api_view(["GET"])
@permission_classes([roles(OWNER, STORE)])
def stock_report(request):
    """Copies on hand now: in the store and with each sales person, class by class, for exams still open."""
    from .period_summary import class_of
    L = Ledger()
    rows = {}
    for e in L.exams.values():
        if e.closed_at:
            continue
        s = L.exam_stats(e)
        if not any([s["in_store"], s["with_sales"], s["to_count"]]):
            continue
        key, name, order = class_of(e)  # extra orders of a class count as one row
        r = rows.setdefault(key, {"name": name, "order": order, "printed": 0, "counted": 0, "issued": 0, "returned": 0, "sold": 0,
                                  "in_store": 0, "being": 0, "with_sales": 0})
        for k in ("printed", "counted", "issued", "returned", "sold", "in_store", "with_sales"):
            r[k] += s[k] or 0
        r["being"] += s["to_count"] or 0
    b = Book()
    if not is_boss(request):  # the store keeper: what is in the store, without the printer's numbers or sales
        b.sheet("In the store", ["Exam and class", "Counted in store", "Given to sales people", "Returned", "In the store now",
                                 "Given out, not yet counted by the sales person"],
                [[r["name"], r["counted"], r["issued"], r["returned"], r["in_store"], r["being"]]
                 for r in sorted(rows.values(), key=lambda r: r["order"]) if r["counted"] or r["issued"]], total=True,
                note=f"Copies in the store {stamp()}, for exams not yet closed. Extra orders of the same class are added together.")
        return xlsx(b.wb, f"store-stock-{timezone.localdate()}.xlsx", request, "Stock in the store", stamp())
    b.sheet("By class", ["Exam and class", "Printed", "Counted in store", "Given to sales people", "Returned", "Sold",
                         "In the store now", "Being counted by sales people", "With sales people now"],
            [[r["name"], r["printed"], r["counted"], r["issued"], r["returned"], r["sold"], r["in_store"], r["being"], r["with_sales"]]
             for r in sorted(rows.values(), key=lambda r: r["order"])], total=True,
            note=f"Copies on hand {stamp()}, for exams not yet closed. Extra orders of the same class are added together.")
    held = []
    for u in L.sales_people():
        st = L.sales_stats(u.id)
        for exam_id, n in st["per_exam"].items():
            e = L.exams.get(exam_id)
            if n > 0 and e and not e.closed_at:
                held.append([u.display_name, class_of(e)[1], n, e.price, n * e.price])
    held.sort(key=lambda r: (r[0], r[1]))
    b.sheet("With each sales person", ["Sales person", "Exam and class", "Copies held", "Price (UGX)", "Value if sold (UGX)"], held,
            total=True, no_sum={"Price (UGX)"}, note="Copies each sales person has accepted and not yet sold or handed back.")
    return xlsx(b.wb, f"stock-{timezone.localdate()}.xlsx", request, "Stock on hand", stamp())


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def schools_report(request):
    """Every school: contacts, when it last bought, what it bought in the period and all time, and what it owes.
    A sales person gets the schools they sold to, with their own sales only."""
    start, end = period(request)
    L = Ledger()
    me = mine(request)
    today = timezone.localdate()
    from .models import School
    rows = {s.id: {"s": s, "visits": 0, "copies": 0, "value": 0, "p_copies": 0, "p_value": 0, "first": None, "last": None,
                   "owes": 0, "sales": set()} for s in School.objects.filter(merged_into__isnull=True)}
    for v in L.visits:
        r = rows.get(v.school_id)
        if not r or (me is not None and v.sales_id != me):
            continue
        r["visits"] += 1
        r["copies"] += v.copies
        r["value"] += L.visit_value(v)
        r["owes"] += max(L.visit_debt(v), 0)
        r["sales"].add(L.name(v.sales_id))
        r["first"] = min(r["first"] or v.date, v.date)
        r["last"] = max(r["last"] or v.date, v.date)
        if (start is None or v.date >= start) and (end is None or v.date <= end):
            r["p_copies"] += v.copies
            r["p_value"] += L.visit_value(v)
    out = sorted([r for r in rows.values() if me is None or r["visits"]], key=lambda r: (-r["p_value"], -r["value"], r["s"].name))
    fmt = lambda d: d.strftime("%d %b %Y") if d else ""  # noqa: E731
    b = Book()
    b.sheet("Schools", ["School", "District", "Contact", "Phone", "Candidates", "Served by", f"Copies ({label(start, end)})",
                        f"Value ({label(start, end)}, UGX)", "Copies (all time)", "Value (all time, UGX)", "Owes now (UGX)",
                        "First bought", "Last bought", "Days since last"],
            [[r["s"].name, r["s"].district, r["s"].contact, r["s"].phone, r["s"].candidates, ", ".join(sorted(r["sales"])),
              r["p_copies"], r["p_value"], r["copies"], r["value"], r["owes"], fmt(r["first"]), fmt(r["last"]),
              (today - r["last"]).days if r["last"] else ""] for r in out], total=True,
            no_sum={"Candidates", "Days since last"},
            note=f"{len(out)} schools. Best buyers in {label(start, end)} first.")
    quiet = [r for r in out if r["last"] and (start and r["last"] < start)]
    if quiet:
        b.sheet("Did not buy this period", ["School", "District", "Phone", "Last bought", "Copies (all time)", "Served by"],
                [[r["s"].name, r["s"].district, r["s"].phone, fmt(r["last"]), r["copies"], ", ".join(sorted(r["sales"]))]
                 for r in sorted(quiet, key=lambda r: r["last"], reverse=True)],
                note="Schools that bought before but not in this period: worth a visit or a call.")
    never = [r for r in out if not r["visits"]] if me is None else []
    if never:
        b.sheet("Never bought", ["School", "District", "Contact", "Phone", "Candidates"],
                [[r["s"].name, r["s"].district, r["s"].contact, r["s"].phone, r["s"].candidates] for r in never],
                note="Schools in the list with no sale yet.")
    return xlsx(b.wb, f"schools-{today}.xlsx", request, "Schools", label(start, end))


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def invoices_report(request):
    """Every invoice in the period, and the total per school and per sales person. A sales person gets their own."""
    start, end = period(request)
    L = Ledger()
    me = mine(request)
    inv = invoice_list(L, [v for v in L.visits if (start is None or v.date >= start) and (end is None or v.date <= end)
                           and (me is None or v.sales_id == me)])
    status = {"paid": "Paid", "owing": "Owing", "overdue": "Overdue"}
    b = Book()
    b.sheet("Invoices", ["Invoice", "Date", "School", "Sales person", "Exam", "Classes", "Copies", "Total (UGX)", "Paid (UGX)",
                         "Balance (UGX)", "Pay by", "Status"],
            [[i["number"], i["date"].strftime("%d %b %Y"), i["school"], i["sales"], i["exam"], i["classes"], i["copies"], i["total"],
              i["paid"], i["balance"], i["due"].strftime("%d %b %Y") if i["due"] else "", status[i["status"]]] for i in inv],
            total=True, note=f"{len(inv)} invoices, {label(start, end)}. One invoice per school delivery (every class given that day).")
    for title, key in (("By school", "school"), ("By sales person", "sales"))[:1 if me else 2]:
        g = {}
        for i in inv:
            r = g.setdefault(i[key], [i[key], 0, 0, 0, 0, 0])
            r[1] += 1
            r[2] += i["copies"]
            r[3] += i["total"]
            r[4] += i["paid"]
            r[5] += i["balance"]
        b.sheet(title, [title[3:].capitalize(), "Invoices", "Copies", "Total (UGX)", "Paid (UGX)", "Balance (UGX)"],
                sorted(g.values(), key=lambda r: -r[3]), total=True)
    return xlsx(b.wb, "invoices.xlsx", request, "Invoices", label(start, end))


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def my_copies_report(request):
    """A sales person's copies now: received (once their count matched), handed back, sold and still held, with the value
    still to sell, and the schools they sold each class to in the period."""
    from .period_summary import class_of
    if is_boss(request):
        from accounts.models import User
        user = User.objects.filter(pk=request.query_params.get("sales"), role=User.Role.SALES).first()
        if not user:
            from rest_framework.response import Response
            return Response({"sales": "Choose a sales person."}, status=400)
    else:
        user = request.user
    start, end = period(request)
    L = Ledger()
    rows = {}
    for x in L.issues:
        if x.sales_id == user.id and x.accepted_at:
            rows.setdefault(x.exam_id, {"received": 0, "returned": 0, "sold": 0})["received"] += x.qty
    for x in L.returns:
        if x.sales_id == user.id:
            rows.setdefault(x.exam_id, {"received": 0, "returned": 0, "sold": 0})["returned"] += x.qty
    for x in L.pending_returns:
        if x.sales_id == user.id:
            rows.setdefault(x.exam_id, {"received": 0, "returned": 0, "sold": 0})["returned"] += x.qty
    for v in L.visits:
        if v.sales_id == user.id:
            rows.setdefault(v.exam_id, {"received": 0, "returned": 0, "sold": 0})["sold"] += v.copies
    out = []
    for exam_id, r in rows.items():
        e = L.exams.get(exam_id)
        if not e:
            continue
        held = r["received"] - r["returned"] - r["sold"]
        out.append((class_of(e)[2], [class_of(e)[1], r["received"], r["returned"], r["sold"], held, e.price, max(held, 0) * e.price]))
    out.sort(key=lambda x: x[0])
    waiting = sum(1 for x in L.issues if x.sales_id == user.id and not x.accepted_at)
    b = Book()
    b.sheet("My copies", ["Exam and class", "Received", "Handed back", "Sold", "Still with me", "Price (UGX)", "Value to sell (UGX)"],
            [r for _, r in out if any(r[1:5])], total=True, no_sum={"Price (UGX)"},
            note=f"{user.display_name}: copies {stamp()}. Received counts copies once your count matched the store's."
                 + (f" {waiting} class{'es' if waiting != 1 else ''} given to you still to collect or count." if waiting else ""))
    sold = defaultdict(lambda: defaultdict(int))
    for v in L.visits:
        if v.sales_id == user.id and (start is None or v.date >= start) and (end is None or v.date <= end):
            sold[v.school.name][class_of(v.exam)[1]] += v.copies
    b.sheet("Sold in the period", ["School", "Exam and class", "Copies"],
            [[sch, cls, n] for sch in sorted(sold) for cls, n in sorted(sold[sch].items())], total=True,
            note=f"What you sold to each school, {label(start, end)}.")
    return xlsx(b.wb, f"my-copies-{timezone.localdate()}.xlsx", request, f"Copies: {user.display_name}", stamp())


@api_view(["GET"])
@permission_classes([roles(OWNER, STORE)])
def given_out_report(request):
    """Copies the store gave to each sales person and took back in the period, class by class, and each hand-over."""
    from .period_summary import class_of
    start, end = period(request)
    L = Ledger()
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    per = defaultdict(lambda: [0, 0])
    each = []
    for x in L.issues:
        if within(day(x.created_at)):
            e = L.exams.get(x.exam_id)
            if not e:
                continue
            per[(L.name(x.sales_id), class_of(e)[2], class_of(e)[1])][0] += x.qty
            state = "Counted, matched" if x.accepted_at else ("Counts differ: owner decides" if x.disputed else
                                                              ("Handed over, not yet counted" if x.handed_at else "Waiting to be collected"))
            each.append((x.created_at, [day(x.created_at).strftime("%d %b %Y"), L.name(x.sales_id), class_of(e)[1], x.qty, x.serials, state]))
    for x in L.returns:
        if within(day(x.accepted_at or x.created_at)):
            e = L.exams.get(x.exam_id)
            if e:
                per[(L.name(x.sales_id), class_of(e)[2], class_of(e)[1])][1] += x.qty
    rows = [[k[0], k[2], v[0], v[1], v[0] - v[1]] for k, v in sorted(per.items(), key=lambda kv: (kv[0][0], kv[0][1]))]
    b = Book()
    b.sheet("By sales person", ["Sales person", "Exam and class", "Given out", "Taken back", "Given out less taken back"], rows,
            total=True, note=f"Copies the store gave to sales people and took back, {label(start, end)}. Extra orders of a class are added together.")
    b.sheet("Each hand-over", ["Date", "Sales person", "Exam and class", "Copies", "Serial numbers", "Where it is"],
            [row for _, row in sorted(each, key=lambda t: t[0])], total=True, no_sum={"Serial numbers"},
            note="Every time copies were given out, oldest first.")
    return xlsx(b.wb, "given-out.xlsx", request, "Copies given to sales people", label(start, end))


@api_view(["GET"])
@permission_classes([roles(OWNER, PRINTER)])
def waiting_print_report(request):
    """Print orders not yet printed: what the printer still has to do, oldest order first."""
    from .period_summary import class_of
    L = Ledger()
    rows = []
    for e in sorted(L.exams.values(), key=lambda x: x.created_at):
        if e.closed_at or L.print_for(e.id):
            continue
        run = L.print_for(e.id, finished_only=False)
        pages = (e.pages or 0) * e.ordered_qty
        rows.append([timezone.localtime(e.created_at).strftime("%d %b %Y"), class_of(e)[1], f"Order {e.order_no}" if e.order_no > 1 else "",
                     e.ordered_qty, e.pages or "", "Both sides" if e.sides == 2 else "One side",
                     round(pages / e.sides) if pages else "", e.note,
                     f"Started on {run.machine} by {L.name(run.created_by_id)}" if run else "Not started"])
    b = Book()
    b.sheet("Waiting to print", ["Ordered", "Exam and class", "Extra order", "Copies", "Pages per copy", "Sides", "Sheets of paper (about)",
                                 "Note", "Where it is"], rows, total=True, no_sum={"Pages per copy"},
            note=f"Print orders not yet printed, {stamp()}, oldest first." if rows else f"Nothing is waiting to print, {stamp()}: every order is printed.")
    return xlsx(b.wb, f"waiting-to-print-{timezone.localdate()}.xlsx", request, "Waiting to print", stamp())


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def cash_report(request):
    """Where the cash is now (with each sales person, each store keeper, waiting for the manager to confirm), and every
    hand-over in the period."""
    start, end = period(request)
    L = Ledger()
    day = lambda dt: timezone.localtime(dt).date()  # noqa: E731
    within = lambda d: (start is None or d >= start) and (end is None or d <= end)  # noqa: E731
    b = Book()
    people = []
    for u in L.sales_people():
        st = L.sales_stats(u.id)
        people.append(["Sales person", u.display_name, st["cash_collected"], st["momo"], st["handed"], st["cash_held"], ""])
    for k in L.store_keepers():
        people.append(["Store keeper", k["name"], k["received"], "", k["handed"], k["held"], k["unconfirmed"]])
    b.sheet("Where the cash is", ["Who", "Name", "Cash collected or received (UGX)", "Mobile money (UGX)", "Handed on (UGX)",
                                  "Holding now (UGX)", "Handed on, not yet confirmed (UGX)"], people, total=True,
            note=f"Cash {stamp()}. Sales people hand cash to the store keeper; the store keeper hands it to the manager or owner, "
                 "who confirms it. Mobile money goes straight to the business number.")
    b.sheet("Cash handed to the store", ["Date", "Sales person", "Amount (UGX)", "Received by"],
            [[day(c.created_at).strftime("%d %b %Y"), L.name(c.sales_id), c.amount, L.name(c.created_by_id)]
             for c in sorted(L.cash, key=lambda c: c.created_at) if within(day(c.created_at))], total=True,
            note=f"Every time a sales person handed cash to the store, {label(start, end)}.")
    b.sheet("Cash handed to the manager", ["Date", "Store keeper", "Amount (UGX)", "How", "Reference", "Confirmed"],
            [[day(h.created_at).strftime("%d %b %Y"), L.name(h.created_by_id), h.amount, h.method, h.ref,
              f"{day(h.confirmed_at):%d %b %Y} by {L.name(h.confirmed_by_id)}" if h.confirmed_at else "Not yet"]
             for h in sorted(L.handovers, key=lambda h: h.created_at) if within(day(h.created_at))], total=True,
            note=f"Every time the store handed cash to the manager or owner, {label(start, end)}.")
    return xlsx(b.wb, f"cash-{timezone.localdate()}.xlsx", request, "Cash", f"Where the cash is, {stamp()}")


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def checks_report(request):
    """Everything that needs a look: problems the checks found, counts that differ, sales below price, paper."""
    from .services import audit
    L = Ledger()
    a = audit(L)
    b = Book()
    b.sheet("Problems found", ["How serious", "What"],
            [["Serious" if f["level"] == "bad" else "Check", f["text"]] for f in a["findings"]],
            note=f"What the checks found, {stamp()}, most serious first.")
    disputes = []
    for x in L.issues:
        if x.disputed and not x.accepted_at:
            disputes.append([timezone.localtime(x.created_at).strftime("%d %b %Y"), "Copies given to a sales person",
                             L.name(x.sales_id), L.exams[x.exam_id].name if x.exam_id in L.exams else "", x.qty, x.sales_count or ""])
    for x in L.pending_returns:
        if x.disputed:
            disputes.append([timezone.localtime(x.created_at).strftime("%d %b %Y"), "Copies handed back to the store",
                             L.name(x.sales_id), L.exams[x.exam_id].name if x.exam_id in L.exams else "", x.sales_count or x.qty, x.store_try or ""])
    b.sheet("Counts to decide", ["Date", "What", "Sales person", "Exam and class", "One count", "Other count"], disputes,
            note="Counts that still differ after counting again. Decide each on the Store screen." if disputes else "No counts are waiting to be decided.")
    from .models import Visit
    pending = [v for v in L.visits if v.price_status == Visit.PriceStatus.PENDING]
    b.sheet("Prices to approve", ["Date", "School", "Sales person", "Exam", "Copies", "Price asked (UGX)", "Set price (UGX)", "Reason"],
            [[v.date.strftime("%d %b %Y"), v.school.name, L.name(v.sales_id), v.exam.name, v.copies, v.price, v.exam.price, v.price_reason]
             for v in pending], note="Sales below the set price, waiting for approval." if pending else "No sale below the set price is waiting for approval.")
    p = L.paper_stats()
    b.sheet("Paper", ["Item", "Sheets"], [["Given to printers", p["issued"]], ["Used (from the copier meters)", p["used"]],
                                          ["Should be left", p["left"]]], note="Paper given out against what the copier meters show was used.")
    return xlsx(b.wb, f"checks-{timezone.localdate()}.xlsx", request, "Checks and problems", stamp())
