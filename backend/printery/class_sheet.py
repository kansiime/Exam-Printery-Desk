"""What was done with an exam, class by class (Baby to P.7): ordered, printed, counted by the store,
issued to sales people, returned and sold, then every step with who did it and when.

A term exam is already one print order per class. Any other exam can carry an optional split by class
at each step; numbers entered without a split show on a "Not split by class" line, so totals always add up.
"""
from collections import defaultdict
from datetime import date, datetime

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .moves import issue_status, return_status
from .models import LEVELS, Exam, ExamSeries, Issue, Level, PrintRun, Return, StoreReceipt, Visit
from .permissions import OWNER, roles

LABEL = dict(Level.choices)
STAGES = ["ordered", "printed", "counted", "issued", "returned", "sold", "value"]  # value: what the copies sold were worth (UGX)
UNSPLIT = "-"


def _who(obj):
    return obj.created_by.display_name if obj.created_by_id else ""


def _split_text(classes):
    return ", ".join(f"{LABEL[c]} {classes[c]:,}" for c in LEVELS if classes.get(c))


def sheet_for(exams, title, subtitle=""):
    exams = list(exams)
    ids = [e.id for e in exams]
    by_id = {e.id: e for e in exams}
    table = defaultdict(lambda: dict.fromkeys(STAGES, 0))
    steps = []
    sales = []
    class_sales = defaultdict(list)  # each class's part of every sale
    sellers = defaultdict(lambda: {"issued": 0, "returned": 0, "sold": 0, "amount": 0, "paid": 0, "owes": 0, "visits": 0,
                                   "classes": defaultdict(int)})

    def put(stage, exam, total, classes):
        total = total or 0
        if exam.level:  # a term exam class: everything belongs to its class
            table[exam.level][stage] += total
            return
        split = 0
        for code, n in (classes or {}).items():
            if code in LEVELS:
                table[code][stage] += n
                split += n
        if total - split:
            table[UNSPLIT][stage] += total - split

    def step(at, who, what, qty, exam, classes=None, extra=""):
        detail = "" if exam.level else _split_text(classes or {})  # a term exam class is in its name
        steps.append({"at": at, "who": who, "what": what, "qty": qty,
                      "exam": exam.name if len(exams) > 1 else "", "classes": detail, "extra": extra})

    for e in exams:
        put("ordered", e, e.ordered_qty, e.classes)
        step(e.created_at, _who(e), "Ordered", e.ordered_qty, e, e.classes)
    for r in PrintRun.objects.filter(exam_id__in=ids, done_at__isnull=False).select_related("created_by"):
        e = by_id[r.exam_id]
        put("printed", e, r.qty, r.classes)
        step(r.done_at, _who(r), "Printed", r.qty, e, r.classes, f"{r.machine} · {r.spoilt} spoilt" if r.spoilt else r.machine)
    for r in StoreReceipt.objects.filter(exam_id__in=ids).select_related("created_by"):
        e = by_id[r.exam_id]
        put("counted", e, r.qty, r.classes)
        step(r.created_at, _who(r), "Counted in store", r.qty, e, r.classes)
    for x in Issue.objects.filter(exam_id__in=ids).select_related("created_by", "sales", "handed_by"):
        e = by_id[x.exam_id]
        put("issued", e, x.qty, x.classes)
        sellers[x.sales.display_name]["issued"] += x.qty
        step(x.created_at, _who(x), f"Issued to {x.sales.display_name}", x.qty, e, x.classes, issue_status(x))
        if x.handed_at and x.handed_by_id and x.handed_by_id != x.created_by_id:
            step(x.handed_at, x.handed_by.display_name, f"Handed over to {x.sales.display_name}", x.qty, e, x.classes)
    for x in Return.objects.filter(exam_id__in=ids).select_related("created_by", "sales", "counted_by"):
        e = by_id[x.exam_id]
        if x.accepted_at:  # only returns both counts agreed on (or the owner decided) are back in stock
            put("returned", e, x.qty, x.classes)
            sellers[x.sales.display_name]["returned"] += x.qty
        started = "Handed back by" if x.created_by_id == x.sales_id else "Returned by"
        step(x.created_at, x.counted_by.display_name if x.counted_by else _who(x), f"{started} {x.sales.display_name}",
             x.qty if (x.counted_at or x.accepted_at) else x.sales_count, e, x.classes, return_status(x))
    for v in Visit.objects.filter(exam_id__in=ids).select_related("sales", "school").prefetch_related("payments"):
        e = by_id[v.exam_id]
        # A rejected discount means the set price applies (as on the school's account).
        price = e.price if v.price_status == Visit.PriceStatus.REJECTED else v.price
        amount = v.copies * price
        paid_later = sum(p.amount for p in v.payments.all())
        put("sold", e, v.copies, v.classes)
        put("value", e, amount, {c: n * price for c, n in (v.classes or {}).items()})
        step(v.created_at, v.sales.display_name, f"Sold to {v.school.name}", v.copies, e, v.classes,
             f"UGX {amount:,}, paid {v.paid + paid_later:,}")
        parts = {e.level: v.copies} if e.level else {c: n for c, n in (v.classes or {}).items() if c in LEVELS and n}
        if not e.level and v.copies - sum(parts.values()) > 0:
            parts[UNSPLIT] = v.copies - sum(parts.values())
        for code, n in parts.items():
            class_sales[code].append({"date": v.date.isoformat(), "school": v.school.name, "sales": v.sales.display_name,
                                      "exam": e.name if len(exams) > 1 else "", "copies": n, "price": price, "amount": n * price})
        who = sellers[v.sales.display_name]
        who["sold"] += v.copies
        who["amount"] += amount
        who["paid"] += v.paid + paid_later
        who["owes"] += amount - v.paid - paid_later
        who["visits"] += 1
        if e.level:
            who["classes"][e.level] += v.copies
        else:
            for c, n in (v.classes or {}).items():
                who["classes"][c] += n
        sales.append({"date": v.date.isoformat(), "school": v.school.name, "sales": v.sales.display_name,
                      "exam": e.name if len(exams) > 1 else "",
                      "classes": LABEL[e.level] if e.level else (_split_text(v.classes or {}) or "Not split"),
                      "copies": v.copies, "price": price, "amount": amount, "paid_now": v.paid, "paid_later": paid_later,
                      "owes": amount - v.paid - paid_later, "method": v.get_method_display(), "note_no": v.note_no,
                      "discount": v.price_status if v.price_status != Visit.PriceStatus.OK else "",
                      "_split": {e.level: v.copies} if e.level else dict(v.classes or {})})

    rows = []
    for code in LEVELS + [UNSPLIT]:
        if code in table and any(table[code].values()):
            rows.append({"level": code, "label": LABEL.get(code, "Not split by class"), **table[code]})
    totals = {s: sum(r[s] for r in rows) for s in STAGES}
    for r in rows + [totals]:
        r["in_store"] = r["counted"] - r["issued"] + r["returned"]
        r["with_sales"] = r["issued"] - r["returned"] - r["sold"]
    steps.sort(key=lambda s: s["at"])
    sales.sort(key=lambda x: (x["date"], x["school"]))
    sales_total = {k: sum(x[k] for x in sales) for k in ("copies", "amount", "paid_now", "paid_later", "owes")}
    for s in steps:
        s["at"] = timezone.localtime(s["at"]).isoformat()
    by_school = {}
    for x in sales:
        sc = by_school.setdefault(x["school"], {"name": x["school"], "visits": 0, "copies": 0, "amount": 0, "paid": 0, "owes": 0,
                                                "sellers": [], "first": x["date"], "last": x["date"], "classes": defaultdict(int)})
        sc["visits"] += 1
        sc["copies"] += x["copies"]
        sc["amount"] += x["amount"]
        sc["paid"] += x["paid_now"] + x["paid_later"]
        sc["owes"] += x["owes"]
        sc["last"] = max(sc["last"], x["date"])
        sc["first"] = min(sc["first"], x["date"])
        if x["sales"] not in sc["sellers"]:
            sc["sellers"].append(x["sales"])
        for c, n in x.pop("_split").items():
            sc["classes"][c] += n
    schools = []
    for sc in sorted(by_school.values(), key=lambda y: (-y["amount"], y["name"])):
        split = dict(sc.pop("classes"))
        schools.append({**sc, "sellers": ", ".join(sc["sellers"]), "classes": _split_text(split) if split else ""})
    by_seller = []
    for name, x in sorted(sellers.items(), key=lambda kv: (-kv[1]["amount"], kv[0])):
        split = dict(x.pop("classes"))
        by_seller.append({"name": name, **x, "holding": x["issued"] - x["returned"] - x["sold"],
                          "classes": _split_text(split) if split else ""})
    return {"title": title, "subtitle": subtitle, "rows": rows, "totals": totals, "steps": steps,
            "sales": sales, "sales_total": sales_total, "by_seller": by_seller, "by_school": schools,
            "class_sales": {code: sorted(lines, key=lambda y: (y["date"], y["school"])) for code, lines in class_sales.items()}}


def name_sheet(text, used):
    """An Excel sheet name: at most 31 characters, none of []:*?/\\, and not used twice."""
    base = "".join(" " if ch in '[]:*?/\\' else ch for ch in text).strip()[:31]
    title, n = base, 2
    while title.lower() in {u.lower() for u in used}:
        title = f"{base[:27]} {n}"
        n += 1
    used.add(title)
    return title


def choices():
    series = [{"key": f"series={s.id}", "title": s.title} for s in ExamSeries.objects.order_by("-year", "-term", "-created_at")[:40]]
    exams = [{"key": f"exam={e.id}", "title": e.name} for e in Exam.objects.filter(series__isnull=True).order_by("-created_at")[:60]]
    return {"series": series, "exams": exams}


def _sheet_by(k, v):
    if k == "series":
        s = get_object_or_404(ExamSeries.objects.all(), pk=v)
        return sheet_for(s.exams.filter(cancelled_at__isnull=True).order_by("level", "order_no"), s.title, "Term exam, class by class")
    e = get_object_or_404(Exam.objects.all(), pk=v)
    return sheet_for([e], e.name, LABEL[e.level] if e.level else "")


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def class_sheet(request):
    """?series=<id> for a term exam, ?exam=<id> for one print order; nothing picks the latest."""
    pick = choices()
    key = next((f"{k}={request.GET[k]}" for k in ("series", "exam") if request.GET.get(k, "").isdigit()), None)
    key = key or next((c["key"] for c in pick["series"] + pick["exams"]), None)
    if not key:
        return Response({"choices": pick, "key": "", "title": "", "subtitle": "", "rows": [], "totals": None, "steps": []})
    k, v = key.split("=")
    return Response({"choices": pick, "key": key, **_sheet_by(k, int(v))})


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def class_sheet_excel(request):
    """The same sheet as an Excel file (or ?file=pdf): by class, sales, steps."""
    from .series import Book, xlsx
    k = next((k for k in ("series", "exam") if request.GET.get(k, "").isdigit()), None)
    if not k:
        return Response({"detail": "Choose an exam."}, status=400)
    d = _sheet_by(k, int(request.GET[k]))
    b = Book()
    cols = [("ordered", "Ordered"), ("printed", "Printed"), ("counted", "Counted in store"), ("issued", "Issued to sales"),
            ("returned", "Returned"), ("sold", "Sold"), ("in_store", "In store now"), ("with_sales", "With sales now"), ("value", "Sales value (UGX)")]
    b.sheet("By class", ["Class"] + [c[1] for c in cols], [[r["label"]] + [r[c[0]] for c in cols] for r in d["rows"]],
            total=True, note=f"{d['title']}: class by class" + (f" ({d['subtitle']})" if d["subtitle"] else ""))
    many = any(x["exam"] for x in d["sales"])
    b.sheet("Sales", ["Date", "School", "Sold by"] + (["Exam"] if many else []) +
            ["Classes", "Copies", "Price", "Amount (UGX)", "Paid at the visit", "Paid later", "Still owed", "Paid by", "Delivery note"],
            [[date.fromisoformat(x["date"]).strftime("%d %b %Y"), x["school"], x["sales"]] + ([x["exam"]] if many else []) +
             [x["classes"], x["copies"], x["price"], x["amount"], x["paid_now"], x["paid_later"], x["owes"], x["method"], x["note_no"]]
             for x in d["sales"]], total=True, note="Every sale: which date, which school, which classes and the amount")
    if d["by_seller"]:
        b.sheet("By sales person", ["Sales person", "Copies issued", "Returned", "Sold", "Still holding", "Schools visited",
                                    "Amount (UGX)", "Paid", "Still owed", "Sold by class"],
                [[x["name"], x["issued"], x["returned"], x["sold"], x["holding"], x["visits"], x["amount"], x["paid"], x["owes"], x["classes"]]
                 for x in d["by_seller"]], total=True, note="Each sales person: what they got from the store, sold, collected and still owe")
    used = {"By class", "Sales", "By sales person", "By school", "Step by step"}
    for x in d["by_seller"]:
        mine = [y for y in d["sales"] if y["sales"] == x["name"]]
        title = name_sheet(f"Sales - {x['name']}", used)
        b.sheet(title, ["Date", "School"] + (["Exam"] if many else []) +
                ["Classes", "Copies", "Price", "Amount (UGX)", "Paid at the visit", "Paid later", "Still owed", "Paid by", "Delivery note"],
                [[date.fromisoformat(y["date"]).strftime("%d %b %Y"), y["school"]] + ([y["exam"]] if many else []) +
                 [y["classes"], y["copies"], y["price"], y["amount"], y["paid_now"], y["paid_later"], y["owes"], y["method"], y["note_no"]]
                 for y in mine], total=True,
                note=f"{x['name']}: issued {x['issued']:,}, returned {x['returned']:,}, sold {x['sold']:,}, still holding {x['holding']:,} copies")
    if d["by_school"]:
        b.sheet("By school", ["School", "Sales", "Copies bought", "Amount (UGX)", "Paid", "Still owed", "Bought by class", "Sold by",
                              "First sale", "Last sale"],
                [[x["name"], x["visits"], x["copies"], x["amount"], x["paid"], x["owes"], x["classes"], x["sellers"],
                  date.fromisoformat(x["first"]).strftime("%d %b %Y"), date.fromisoformat(x["last"]).strftime("%d %b %Y")]
                 for x in d["by_school"]], total=True, note="Each school: what it bought, what it paid and what it still owes")
    for x in d["by_school"]:
        mine = [y for y in d["sales"] if y["school"] == x["name"]]
        title = name_sheet(f"School - {x['name']}", used)
        b.sheet(title, ["Date", "Sold by"] + (["Exam"] if many else []) +
                ["Classes", "Copies", "Price", "Amount (UGX)", "Paid at the visit", "Paid later", "Still owed", "Paid by", "Delivery note"],
                [[date.fromisoformat(y["date"]).strftime("%d %b %Y"), y["sales"]] + ([y["exam"]] if many else []) +
                 [y["classes"], y["copies"], y["price"], y["amount"], y["paid_now"], y["paid_later"], y["owes"], y["method"], y["note_no"]]
                 for y in mine], total=True,
                note=f"{x['name']}: bought {x['copies']:,} copies for UGX {x['amount']:,}, paid {x['paid']:,}, still owes {x['owes']:,}")
    for row in d["rows"]:
        lines = d["class_sales"].get(row["level"], [])
        title = name_sheet(f"Class - {row['label']}", used)
        b.sheet(title, ["Date", "School", "Sold by"] + (["Exam"] if many else []) + ["Copies", "Price", "Amount (UGX)"],
                [[date.fromisoformat(y["date"]).strftime("%d %b %Y"), y["school"], y["sales"]] + ([y["exam"]] if many else []) +
                 [y["copies"], y["price"], y["amount"]] for y in lines], total=True,
                note=f"{row['label']}: ordered {row['ordered']:,}, printed {row['printed']:,}, counted {row['counted']:,}, "
                     f"issued {row['issued']:,}, returned {row['returned']:,}, sold {row['sold']:,}, in store {row['in_store']:,}, "
                     f"with sales {row['with_sales']:,}. Below: this class's copies in each sale.")
    many = any(x["exam"] for x in d["steps"])
    b.sheet("Step by step", ["When", "What", "Copies"] + (["Exam"] if many else []) + ["Classes", "By", "Details"],
            [[datetime.fromisoformat(x["at"]).strftime("%d %b %Y %H:%M"), x["what"], x["qty"]] + ([x["exam"]] if many else []) +
             [x["classes"], x["who"], x["extra"]] for x in d["steps"]], note="Who did what, and when")
    safe = "".join(ch if ch.isalnum() else "-" for ch in d["title"]).strip("-").lower()[:60] or "exam"
    return xlsx(b.wb, f"what-was-done-{safe}.xlsx", request, f"What was done: {d['title']}", d["subtitle"])
