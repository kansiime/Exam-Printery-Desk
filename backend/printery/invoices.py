"""Invoices for exams given out to a school.

A delivery is every class a sales person gave one school on one day (each class is its own visit), so it
gets one invoice, INV-000123, numbered by the delivery's first visit. Any visit of the delivery opens the
same invoice. It lists each class with copies, price and amount, what was paid at delivery and since, the
balance due, the date the school promised to pay and how to pay.
"""
from io import BytesIO

from django.conf import settings
from django.utils import timezone

from .models import Level, Payment, Visit

LEVEL_NAME = dict(Level.choices)
LEVEL_ORDER = {code: i for i, (code, _) in enumerate(Level.choices)}


def delivery(visit):
    """The visits given to the same school by the same sales person on the same day, oldest first.
    Cancelled visits stay out, unless the visit asked for is itself cancelled."""
    qs = Visit.all_objects.select_related("exam", "school", "sales").filter(
        school_id=visit.school_id, sales_id=visit.sales_id, date=visit.date)
    if not visit.cancelled_at:
        qs = qs.filter(cancelled_at__isnull=True)
    else:
        qs = qs.filter(pk=visit.pk)
    return list(qs.order_by("id"))


def lead_id(visit):
    vs = delivery(visit)
    return vs[0].id if vs else visit.id


def price_of(v):
    return v.exam.price if v.price_status == Visit.PriceStatus.REJECTED else v.price


def lines(visits):
    """One line per class: (description, class, copies, price, amount)."""
    out = []
    for v in visits:
        price = price_of(v)
        split = {k: int(n) for k, n in (v.classes or {}).items() if int(n or 0) > 0}
        if split and not v.exam.level:
            for code in sorted(split, key=lambda c: -LEVEL_ORDER.get(c, -1)):  # P.7 first
                out.append((v.exam.name, LEVEL_NAME.get(code, code), split[code], price, split[code] * price, v))
        else:
            cls = LEVEL_NAME.get(v.exam.level, "")
            name = v.exam.name.replace(f" · {cls}", "") if cls else v.exam.name  # the class has its own column
            out.append((name, cls, v.copies, price, v.copies * price, v))
    out.sort(key=lambda x: (-LEVEL_ORDER[x[5].exam.level] if x[5].exam.level else 0, x[5].id))  # P.7 first, like everywhere else
    return [x[:5] for x in out]


def facts(visit):
    vs = delivery(visit)
    first = vs[0]
    rows = lines(vs)
    total = sum(r[4] for r in rows)
    paid_at = sum(v.paid for v in vs)
    later = sum(p.amount for p in Payment.all_objects.filter(visit__in=vs, cancelled_at__isnull=True))
    dues = [v.due for v in vs if v.due]
    notes = sorted({v.note_no for v in vs if v.note_no})
    discounts = [f"{v.exam.name}: {v.price_reason}" for v in vs
                 if v.price_reason and v.price_status in (Visit.PriceStatus.APPROVED, Visit.PriceStatus.PENDING)]
    return {
        "number": f"INV-{first.id:06d}", "lead": first.id, "visits": vs, "school": first.school,
        "date": first.date, "due": min(dues) if dues else None, "sales": first.sales.display_name,
        "rows": rows, "copies": sum(r[2] for r in rows), "total": total, "paid_at": paid_at, "later": later,
        "balance": max(total - paid_at - later, 0), "notes": notes, "discounts": discounts,
        "serials": [f"{v.exam.name}: {v.serials}" for v in vs if v.serials],
        "cancelled": first.cancelled_at,
        "cancel_reason": first.cancel_reason,
    }


def pdf(visit, check):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Paragraph, Table, TableStyle

    from .services import ugx

    f = facts(visit)
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Invoice {f['number']}")
    w, h = A4
    L, R = 16 * mm, w - 16 * mm
    blue, muted, ink = colors.HexColor("#2153E0"), colors.HexColor("#5B6475"), colors.HexColor("#111827")
    line = colors.HexColor("#E3E7EF")

    # header band
    c.setFillColor(blue)
    c.rect(0, h - 30 * mm, w, 30 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(L, h - 15 * mm, settings.BUSINESS_NAME)
    c.setFont("Helvetica", 9)
    contact = " · ".join(x for x in [settings.BUSINESS_PHONE, settings.BUSINESS_ADDRESS] if x)
    if contact:
        c.drawString(L, h - 22 * mm, contact)
    c.setFont("Helvetica-Bold", 22)
    c.drawRightString(R, h - 15 * mm, "INVOICE")
    c.setFont("Helvetica", 9)
    c.drawRightString(R, h - 22 * mm, "and delivery note")

    # bill to / invoice facts
    y = h - 42 * mm
    c.setFillColor(muted)
    c.setFont("Helvetica", 8)
    c.drawString(L, y, "BILL TO")
    c.setFillColor(ink)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(L, y - 6 * mm, f["school"].name[:60])
    c.setFont("Helvetica", 9)
    yy = y - 11 * mm
    for t in [f["school"].contact, f["school"].district, f["school"].phone]:
        if t:
            c.drawString(L, yy, t)
            yy -= 4.5 * mm

    facts_right = [("Invoice no.", f["number"]), ("Date", f["date"].strftime("%d %b %Y")),
                   ("Pay by", f["due"].strftime("%d %b %Y") if f["due"] else ("Paid" if not f["balance"] else "On receipt")),
                   ("Delivery note" if len(f["notes"]) < 2 else "Delivery notes",
                    ", ".join(f["notes"]) if len(f["notes"]) < 3 else f"{f['notes'][0]} and {len(f['notes']) - 1} more"), ("Served by", f["sales"])]
    yy2 = y
    for label, value in facts_right:
        c.setFillColor(muted)
        c.setFont("Helvetica", 8)
        c.drawString(w / 2 + 20 * mm, yy2, label)
        c.setFillColor(ink)
        c.setFont("Helvetica-Bold" if label == "Invoice no." else "Helvetica", 9)
        c.drawRightString(R, yy2, str(value)[:40])
        yy2 -= 5 * mm
    y = min(yy, yy2) - 6 * mm

    # line table
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=9, leading=11, textColor=ink)
    data = [["#", "Exam", "Class", "Copies", "Price per copy", "Amount (UGX)"]]
    for i, (exam, cls, n, price, amount) in enumerate(f["rows"], 1):
        data.append([str(i), Paragraph(exam, cell), cls, f"{n:,}", f"{price:,}", f"{amount:,}"])
    data.append(["", "", "Total", f"{f['copies']:,}", "", f"{f['total']:,}"])
    widths = [8 * mm, 66 * mm, 24 * mm, 20 * mm, 30 * mm, R - L - 148 * mm]
    t = Table(data, colWidths=widths, repeatRows=1)
    last = len(data) - 1
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
        ("TEXTCOLOR", (0, 0), (-1, 0), muted),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F5F9")),
        ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
        ("FONT", (0, last), (-1, last), "Helvetica-Bold", 9.5),
        ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, last - 1), 0.5, line),
        ("LINEABOVE", (0, last), (-1, last), 1, ink),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    tw, th = t.wrapOn(c, R - L, y)
    t.drawOn(c, L, y - th)
    y = y - th - 8 * mm

    # money summary on the right
    summary = [("Total", ugx(f["total"])), ("Paid at delivery", ugx(f["paid_at"]))]
    if f["later"]:
        summary.append(("Paid since", ugx(f["later"])))
    summary.append(("Balance due", ugx(f["balance"])))
    x0 = w / 2 + 20 * mm
    for label, value in summary:
        big = label == "Balance due"
        if big:
            y -= 3 * mm
            c.setFillColor(colors.HexColor("#FDECEC") if f["balance"] else colors.HexColor("#E8F6EE"))
            c.rect(x0 - 3 * mm, y - 3 * mm, R - x0 + 3 * mm, 9 * mm, stroke=0, fill=1)
        c.setFillColor(muted if not big else ink)
        c.setFont("Helvetica-Bold" if big else "Helvetica", 11 if big else 9)
        c.drawString(x0, y, label)
        c.setFillColor(colors.HexColor("#B42318") if big and f["balance"] else (colors.HexColor("#067647") if big else ink))
        c.drawRightString(R - 2 * mm, y, value)
        y -= 10 * mm if big else 6 * mm

    # notes on the left
    ny = y + (len(summary) * 6 + 4) * mm
    left = []
    if f["discounts"]:
        left.append("Price agreed: " + "; ".join(f["discounts"]))
    if len(f["notes"]) > 2:
        left.append("Delivery notes: " + ", ".join(f["notes"]))
    if f["serials"]:
        left.append("Serial numbers: " + "; ".join(f["serials"]))
    if f["balance"]:
        pay = settings.BUSINESS_PAY_TO or "cash to your sales person, or mobile money to the business number"
        left.append(f"How to pay: {pay}. Quote {f['number']} when you pay.")
    else:
        left.append("Thank you. This invoice is fully paid.")
    note = ParagraphStyle("note", fontName="Helvetica", fontSize=8.5, leading=11, textColor=muted)
    for text in left:
        p = Paragraph(text, note)
        pw, ph = p.wrap(w / 2 - L + 8 * mm, ny)
        p.drawOn(c, L, ny - ph)
        ny -= ph + 2 * mm
    y = min(y, ny) - 4 * mm

    if f["cancelled"]:
        c.saveState()
        c.setFillColor(colors.HexColor("#B42318"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(L, y, f"CANCELLED {timezone.localtime(f['cancelled']):%d %b %Y}: {f['cancel_reason']}"[:95])
        c.translate(w / 2, h / 2)
        c.rotate(30)
        c.setFillColor(colors.Color(0.7, 0.14, 0.09, alpha=0.15))
        c.setFont("Helvetica-Bold", 90)
        c.drawCentredString(0, 0, "CANCELLED")
        c.restoreState()

    # signatures and footer
    sy = 42 * mm
    c.setStrokeColor(muted)
    c.setFillColor(muted)
    c.setFont("Helvetica", 8)
    for x, label in [(L, f"Issued by: {f['sales']}"), (w / 2 + 8 * mm, "Received by (school): name, signature, stamp")]:
        c.line(x, sy, x + 70 * mm, sy)
        c.drawString(x, sy - 4 * mm, label)
    c.setStrokeColor(line)
    c.line(L, 24 * mm, R, 24 * mm)
    c.drawString(L, 19 * mm, f"Check code: {check}")
    c.drawString(L, 15 * mm, "Open the invoice link to see the printery's own copy. An invoice that differs is not valid.")
    c.drawRightString(R, 19 * mm, f"Printed {timezone.localtime():%d %b %Y %H:%M}")
    c.showPage()
    c.save()
    return buf.getvalue()


def invoice_list(L, visits):
    """The invoices for these visits, newest first, for the owner's reports. Works from the ledger already loaded,
    grouping visits the same way the invoice does (one school, one sales person, one day)."""
    today = timezone.localdate()
    paid_later = {}
    for p in L.payments:
        paid_later[p.visit_id] = paid_later.get(p.visit_id, 0) + p.amount
    groups = {}
    for v in visits:
        groups.setdefault((v.school_id, v.sales_id, v.date), []).append(v)
    out = []
    for vs in groups.values():
        vs.sort(key=lambda v: v.id)
        first = vs[0]
        total = sum(L.visit_value(v) for v in vs)
        paid = sum(v.paid + paid_later.get(v.id, 0) for v in vs)
        balance = max(total - paid, 0)
        dues = [v.due for v in vs if v.due]
        due = min(dues) if dues else None
        classes = sorted(vs, key=lambda v: -LEVEL_ORDER.get(v.exam.level, -1) if v.exam.level else 0)
        out.append({
            "id": first.id, "number": f"INV-{first.id:06d}", "date": first.date, "school": first.school.name,
            "school_id": first.school_id, "sales": L.name(first.sales_id), "sales_id": first.sales_id,
            "classes": ", ".join(dict.fromkeys(LEVEL_NAME.get(v.exam.level, "") or v.exam.name for v in classes)),  # extra orders once
            "exam": " / ".join(sorted({v.exam.name.split(" · ")[0] for v in vs})),
            "copies": sum(v.copies for v in vs), "total": total, "paid": paid, "balance": balance, "due": due,
            "status": "paid" if not balance else ("overdue" if due and due < today else "owing"),
        })
    out.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    return out
