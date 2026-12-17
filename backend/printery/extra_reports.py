"""More reports for the owner's report library: debts by age, stock on hand, the school list and invoices.
Each is an Excel download, or a PDF with ?file=pdf."""
from collections import defaultdict

from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes

from .invoices import invoice_list
from .permissions import OWNER, roles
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


def stamp():
    return f"as of {timezone.localtime():%d %b %Y %H:%M}"


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def debts_report(request):
    """What schools owe today, by how old the debt is: per school, per sales person and each unpaid invoice."""
    L = Ledger()
    today = timezone.localdate()
    unpaid = [i for i in invoice_list(L, L.visits) if i["balance"] > 0]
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
    b.sheet("By sales person", ["Sales person", "Schools owing", "Owed (UGX)"] + ages + ["Overdue (UGX)"],
            [[p["name"], len(p["schools"]), p["owed"], *p["ages"], p["overdue"]] for p in sorted(people.values(), key=lambda p: -p["owed"])],
            total=True, note="Money still owed by the schools each sales person served.")
    b.sheet("Unpaid invoices", ["Invoice", "Date", "Days old", "School", "Sales person", "Classes", "Total (UGX)", "Paid (UGX)",
                                "Balance (UGX)", "Pay by", "Overdue"],
            [[i["number"], i["date"].strftime("%d %b %Y"), (today - i["date"]).days, i["school"], i["sales"], i["classes"], i["total"],
              i["paid"], i["balance"], i["due"].strftime("%d %b %Y") if i["due"] else "", "Yes" if i["status"] == "overdue" else ""]
             for i in sorted(unpaid, key=lambda i: i["date"])], total=True, no_sum={"Invoice", "Date", "Days old", "Pay by"},
            note="Oldest first.")
    return xlsx(b.wb, f"debts-{today}.xlsx", request, "Debts by age", f"What schools owe, {stamp()}")


@api_view(["GET"])
@permission_classes([roles(OWNER)])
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
@permission_classes([roles(OWNER)])
def schools_report(request):
    """Every school: contacts, when it last bought, what it bought in the period and all time, and what it owes."""
    start, end = period(request)
    L = Ledger()
    today = timezone.localdate()
    from .models import School
    rows = {s.id: {"s": s, "visits": 0, "copies": 0, "value": 0, "p_copies": 0, "p_value": 0, "first": None, "last": None,
                   "owes": 0, "sales": set()} for s in School.objects.filter(merged_into__isnull=True)}
    for v in L.visits:
        r = rows.get(v.school_id)
        if not r:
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
    out = sorted(rows.values(), key=lambda r: (-r["p_value"], -r["value"], r["s"].name))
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
    never = [r for r in out if not r["visits"]]
    if never:
        b.sheet("Never bought", ["School", "District", "Contact", "Phone", "Candidates"],
                [[r["s"].name, r["s"].district, r["s"].contact, r["s"].phone, r["s"].candidates] for r in never],
                note="Schools in the list with no sale yet.")
    return xlsx(b.wb, f"schools-{today}.xlsx", request, "Schools", label(start, end))


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def invoices_report(request):
    """Every invoice in the period, and the total per school and per sales person."""
    start, end = period(request)
    L = Ledger()
    inv = invoice_list(L, [v for v in L.visits if (start is None or v.date >= start) and (end is None or v.date <= end)])
    status = {"paid": "Paid", "owing": "Owing", "overdue": "Overdue"}
    b = Book()
    b.sheet("Invoices", ["Invoice", "Date", "School", "Sales person", "Exam", "Classes", "Copies", "Total (UGX)", "Paid (UGX)",
                         "Balance (UGX)", "Pay by", "Status"],
            [[i["number"], i["date"].strftime("%d %b %Y"), i["school"], i["sales"], i["exam"], i["classes"], i["copies"], i["total"],
              i["paid"], i["balance"], i["due"].strftime("%d %b %Y") if i["due"] else "", status[i["status"]]] for i in inv],
            total=True, note=f"{len(inv)} invoices, {label(start, end)}. One invoice per school delivery (every class given that day).")
    for title, key in (("By school", "school"), ("By sales person", "sales")):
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
