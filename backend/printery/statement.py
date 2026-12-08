"""A school's full account: every sale, every payment, a running balance, promises, reminders and checks.

The manager sees everything; a sales person sees only their own sales to the school.
"""
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import DebtNote, School, SchoolCheck, Visit, WhatsAppMessage
from .notify import OWNER, SALES, photo_url
from .permissions import is_boss, roles
from .services import Ledger

METHOD = {"cash": "Cash", "momo": "Mobile money", "unpaid": "Not paid"}


def statement(school, request):
    L = Ledger()
    today = timezone.localdate()
    boss = is_boss(request)
    visits = sorted((v for v in L.visits if v.school_id == school.id and (boss or v.sales_id == request.user.id)), key=lambda v: (v.date, v.id))
    sales, lines = [], []
    for v in visits:
        e = v.exam
        value = L.visit_value(v)
        later = sorted(L._payments_by_visit[v.id], key=lambda p: p.created_at)
        paid = v.paid + sum(p.amount for p in later)
        owes = value - paid
        series_label = e.name
        payments = []
        if v.paid:
            payments.append({"date": v.date, "amount": v.paid, "method": METHOD.get(v.method, v.method), "ref": v.momo_id,
                             "by": L.name(v.sales_id), "when": "Paid at the sale"})
        for p in later:
            payments.append({"date": timezone.localtime(p.created_at).date(), "amount": p.amount, "method": METHOD.get(p.method, p.method),
                             "ref": p.momo_id, "by": L.name(p.created_by_id), "collected_by": L.name(p.sales_id) if p.sales_id else "",
                             "when": "Paid later", "id": p.id})
        discount = ""
        if v.price_status != Visit.PriceStatus.OK:
            discount = f"{v.get_price_status_display()}: sold at UGX {v.price:,} instead of UGX {e.price:,}" + (f" ({v.price_reason})" if v.price_reason else "")
        sales.append({
            "id": v.id, "date": v.date, "exam": series_label, "copies": v.copies, "price": v.price if v.price_status != Visit.PriceStatus.REJECTED else e.price,
            "value": value, "paid": paid, "owes": owes, "due": v.due, "overdue_days": (today - v.due).days if v.due and v.due < today and owes > 0 else 0,
            "age_days": (today - v.date).days, "sold_by": L.name(v.sales_id), "note_no": v.note_no, "note_photo": photo_url(v.note_photo),
            "serials": v.serials, "discount": discount, "confirmation": v.confirmation, "notes": v.notes, "payments": payments,
            "status": "Paid" if owes <= 0 else "Overdue" if v.due and v.due < today else "Owes",
        })
        lines.append({"date": v.date, "order": 0, "what": f"Sale: {v.copies:,} copies of {series_label} at UGX {sales[-1]['price']:,}"
                      + (f" (delivery note {v.note_no})" if v.note_no else ""), "charge": value, "paid": 0, "by": L.name(v.sales_id)})
        for p in payments:
            lines.append({"date": p["date"], "order": 1, "what": f"Payment for {series_label}: {p['method']}" + (f" {p['ref']}" if p["ref"] else ""),
                          "charge": 0, "paid": p["amount"], "by": p.get("collected_by") or p["by"]})
    lines.sort(key=lambda x: (x["date"], x["order"]))
    balance = 0
    for x in lines:
        balance += x["charge"] - x["paid"]
        x["balance"] = balance
        del x["order"]
    owing = [s for s in sales if s["owes"] > 0]
    pays = [p for s in sales for p in s["payments"]]
    last_pay = max(pays, key=lambda p: p["date"]) if pays else None
    ageing = {"under_30": 0, "30_60": 0, "over_60": 0}
    for s in owing:
        ageing["under_30" if s["age_days"] < 30 else "30_60" if s["age_days"] <= 60 else "over_60"] += s["owes"]
    notes = [{"date": n.created_at, "text": n.text, "promised_amount": n.promised_amount, "promised_date": n.promised_date,
              "by": n.created_by.display_name if n.created_by else ""} for n in DebtNote.objects.filter(school=school).select_related("created_by")]
    promise = next((n for n in notes if n["promised_date"]), None)
    if promise:
        noted_on = timezone.localtime(promise["date"]).date()
        paid_since = sum(p["amount"] for p in pays if p["date"] >= noted_on)
        kept = paid_since >= (promise["promised_amount"] or 1)
        promise = {**promise, "paid_since": paid_since,
                   "state": "Kept" if kept else "Broken" if promise["promised_date"] < today else "Waiting"}
    reminders = [{"date": m.created_at, "kind": m.kind, "amount": m.amount, "status": m.status}
                 for m in WhatsAppMessage.objects.filter(school=school).order_by("-created_at")[:20]] if boss else []
    checks = [{"date": c.created_at, "kind": c.get_kind_display(), "result": c.get_result_display() if c.result else "", "note": c.note,
               "by": c.created_by.display_name if c.created_by else ""}
              for c in SchoolCheck.objects.filter(school=school).select_related("created_by")[:20]] if boss else []
    total = lambda k: sum(s[k] for s in sales)  # noqa: E731
    return {
        "school": {"id": school.id, "name": school.name, "district": school.district, "contact": school.contact, "phone": school.phone,
                   "candidates": school.candidates, "sellers": sorted({s["sold_by"] for s in sales})},
        "summary": {"sales": len(sales), "copies": total("copies"), "value": total("value"), "paid": total("paid"), "owes": total("owes"),
                    "overdue": sum(s["owes"] for s in owing if s["overdue_days"] > 0),
                    "oldest_unpaid_days": max((s["age_days"] for s in owing), default=0),
                    "last_payment": last_pay, "first_sale": sales[0]["date"] if sales else None, "ageing": ageing},
        "promise": promise, "sales": sales[::-1], "lines": lines, "notes": notes, "reminders": reminders, "checks": checks,
        "only_mine": not boss, "as_of": today,
    }


def find(request, school_id):
    school = School.objects.filter(pk=school_id).first()
    if school and not is_boss(request) and not Visit.objects.filter(school=school, sales=request.user).exists():
        return None  # a sales person sees only schools they sold to
    return school


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def school_statement(request, school_id):
    school = find(request, school_id)
    if not school:
        return Response(status=404)
    return Response(statement(school, request))


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def school_statement_excel(request, school_id):
    from django.conf import settings

    from .series import Book, xlsx
    school = find(request, school_id)
    if not school:
        return Response(status=404)
    st = statement(school, request)
    name = "".join(ch if ch.isalnum() else "-" for ch in st["school"]["name"]).strip("-")
    if request.query_params.get("file") == "pdf":
        from .pdf import pdf_response, statement_pdf
        return pdf_response(statement_pdf(st), f"statement-{name}.pdf")
    s, sm = st["school"], st["summary"]
    b = Book()
    lp = sm["last_payment"]
    b.sheet("Summary", ["Item", "Value"], [
        ["School", s["name"]], ["District", s["district"]], ["Contact person", s["contact"]], ["Phone", s["phone"]],
        ["Sold by", ", ".join(s["sellers"])], ["Sales", sm["sales"]], ["Copies bought", sm["copies"]], ["Value (UGX)", sm["value"]],
        ["Paid (UGX)", sm["paid"]], ["Owes (UGX)", sm["owes"]], ["Of which overdue (UGX)", sm["overdue"]],
        ["Oldest unpaid sale (days)", sm["oldest_unpaid_days"]],
        ["Last payment", f"UGX {lp['amount']:,} on {lp['date']:%d %b %Y} ({lp['method']})" if lp else "None"],
        ["Promise", (f"UGX {st['promise']['promised_amount']:,} " if st["promise"] and st["promise"]["promised_amount"] else "")
         + (f"by {st['promise']['promised_date']:%d %b %Y}: {st['promise']['state']}" if st["promise"] else "None")],
        ["Statement date", f"{st['as_of']:%d %b %Y}"]], note=f"{settings.BUSINESS_NAME}: account of {s['name']}")
    b.sheet("Statement", ["Date", "What", "Charged (UGX)", "Paid (UGX)", "Balance (UGX)", "By"],
            [[x["date"], x["what"], x["charge"] or "", x["paid"] or "", x["balance"], x["by"]] for x in st["lines"]],
            note="Every sale and payment in date order, with the running balance")
    b.sheet("Sales", ["Date", "Exam", "Copies", "Price", "Value", "Paid", "Owes", "Status", "Promised by", "Days overdue", "Sold by",
                      "Delivery note", "Serials", "Discount"],
            [[x["date"], x["exam"], x["copies"], x["price"], x["value"], x["paid"], x["owes"], x["status"], x["due"] or "", x["overdue_days"] or "",
              x["sold_by"], x["note_no"], x["serials"], x["discount"]] for x in st["sales"][::-1]], total=True,
            no_sum=Book.NO_SUM + ("Days overdue",))
    b.sheet("Payments", ["Date", "For", "Amount (UGX)", "How", "Reference", "Recorded by", "When"],
            [[p["date"], x["exam"], p["amount"], p["method"], p["ref"], p.get("collected_by") or p["by"], p["when"]]
             for x in st["sales"][::-1] for p in x["payments"]], total=True)
    b.sheet("Notes and promises", ["Date", "What they said", "Promised (UGX)", "Promised by", "Noted by"],
            [[timezone.localtime(n["date"]).strftime("%d %b %Y"), n["text"], n["promised_amount"] or "", n["promised_date"] or "", n["by"]]
             for n in st["notes"]])
    return xlsx(b.wb, f"statement-{name}.xlsx")
