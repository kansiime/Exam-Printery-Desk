"""PDF reports: a school's statement with the business letterhead, and a PDF of any Excel report
(each sheet becomes a titled table, wide ones on landscape pages)."""
from datetime import date, datetime
from io import BytesIO

from django.conf import settings
from django.http import HttpResponse
from django.utils import timezone

BLUE, INK, MUTED, LINE, BAD, SOFT = "#2153E0", "#111827", "#5B6475", "#E3E7EF", "#B42318", "#F3F5F9"


def pdf_response(data, filename):
    resp = HttpResponse(data, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


def wants_pdf(request):
    return request is not None and request.query_params.get("file") == "pdf"


def show(v):
    """A cell value as text: numbers with commas, dates as 08 Dec 2026."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"
    if isinstance(v, datetime):
        if timezone.is_aware(v):
            v = timezone.localtime(v)
        return v.strftime("%d %b %Y") if (v.hour, v.minute) == (0, 0) else v.strftime("%d %b %Y %H:%M")
    if isinstance(v, date):
        return v.strftime("%d %b %Y")
    return str(v)


def styles():
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    base = getSampleStyleSheet()
    return {
        "h1": ParagraphStyle("h1", parent=base["Heading1"], fontSize=15, leading=18, textColor=colors.HexColor(INK), spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontSize=11.5, leading=14, textColor=colors.HexColor(INK), spaceBefore=8, spaceAfter=4,
                             keepWithNext=1),
        "body": ParagraphStyle("body", parent=base["Normal"], fontSize=9, leading=12, textColor=colors.HexColor(INK)),
        "muted": ParagraphStyle("muted", parent=base["Normal"], fontSize=8, leading=10.5, textColor=colors.HexColor(MUTED)),
        "bad": ParagraphStyle("bad", parent=base["Normal"], fontSize=9, leading=12, textColor=colors.HexColor(BAD)),
    }


def esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def letterhead(title, subtitle=""):
    """Draws the blue business band at the top of every page, and page numbers at the bottom."""
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    printed = timezone.localtime().strftime("%d %b %Y %H:%M")

    def draw(c, doc):
        w, h = doc.pagesize
        c.saveState()
        c.setFillColor(colors.HexColor(BLUE))
        c.rect(0, h - 20 * mm, w, 20 * mm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(14 * mm, h - 11 * mm, settings.BUSINESS_NAME)
        c.setFont("Helvetica", 8.5)
        contact = " · ".join(x for x in [getattr(settings, "BUSINESS_PHONE", ""), getattr(settings, "BUSINESS_ADDRESS", "")] if x)
        if contact:
            c.drawString(14 * mm, h - 16 * mm, contact)
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(w - 14 * mm, h - 11 * mm, title[:80])
        if subtitle:
            c.setFont("Helvetica", 8.5)
            c.drawRightString(w - 14 * mm, h - 16 * mm, subtitle[:100])
        c.setFillColor(colors.HexColor(MUTED))
        c.setFont("Helvetica", 7.5)
        c.drawString(14 * mm, 8 * mm, f"Printed {printed}")
        c.drawRightString(w - 14 * mm, 8 * mm, f"Page {doc.page}")
        c.restoreState()
    return draw


def doc_for(buf, landscape_=False, title=""):
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate
    return SimpleDocTemplate(buf, pagesize=landscape(A4) if landscape_ else A4, leftMargin=14 * mm, rightMargin=14 * mm,
                             topMargin=26 * mm, bottomMargin=16 * mm, title=title, author=settings.BUSINESS_NAME)


def table(head, rows, width, numeric=None, total_row=False, font=8.0, weights=None):
    """A styled table that wraps long text and repeats its heading on each page."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Table, TableStyle

    n = len(head)
    numeric = numeric if numeric is not None else [all(isinstance(r[i], (int, float)) or r[i] in ("", None) for r in rows) and
                                                   any(isinstance(r[i], (int, float)) for r in rows) for i in range(n)]
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=font, leading=font * 1.25, textColor=colors.HexColor(INK))
    right = ParagraphStyle("cellr", parent=cell, alignment=2)
    headst = ParagraphStyle("head", parent=cell, fontName="Helvetica-Bold", textColor=colors.white)
    headr = ParagraphStyle("headr", parent=headst, alignment=2)
    if weights is None:
        weights = []
        for i in range(n):
            word = max((len(w) for w in str(head[i]).split()), default=0) + 1  # a heading word never breaks
            longest = max([len(show(r[i])) for r in rows[:300]] + [len(str(head[i])) * 0.6])
            weights.append(max(word, min(max(longest, 4), 40)))
    total = sum(weights) or 1
    widths = [width * w / total for w in weights]
    bold = ParagraphStyle("bold", parent=cell, fontName="Helvetica-Bold")
    boldr = ParagraphStyle("boldr", parent=bold, alignment=2)
    data = [[Paragraph(esc(h), headr if numeric[i] else headst) for i, h in enumerate(head)]]
    for k, r in enumerate(rows):
        last = total_row and k == len(rows) - 1
        data.append([Paragraph(esc(show(v)), (boldr if last else right) if numeric[i] else (bold if last else cell)) for i, v in enumerate(r)])
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BLUE)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor(LINE)),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
          ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]
    for i in range(1, len(data)):
        if i % 2 == 0:
            st.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor(SOFT)))
    if total_row and rows:
        st += [("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E8EEFD")), ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor(BLUE))]
    t.setStyle(TableStyle(st))
    return t


# ---------- any Excel report as a PDF ----------
def sheet_parts(ws):
    """(notes above the table, heading, rows) from a sheet written by Book.sheet or the reports Excel."""
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    head_i = 0
    for i, row in enumerate(ws.iter_rows()):
        fill = row[0].fill
        if fill is not None and fill.fgColor is not None and str(fill.fgColor.rgb or "").upper().endswith("2153E0"):
            head_i = i
            break
    notes = [str(r[0]) for r in rows[:head_i] if r and r[0]]
    head = rows[head_i] if rows else []
    while head and head[-1] in (None, ""):
        head = head[:-1]
    n = len(head)
    body = [r[:n] + [""] * (n - len(r[:n])) for r in rows[head_i + 1:] if any(v not in (None, "") for v in r[:n])]
    return notes, [str(h or "") for h in head], body


def workbook_pdf(wb, title, subtitle=""):
    from reportlab.lib.units import mm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import CondPageBreak, PageBreak, Paragraph, Spacer

    S = styles()
    # A heading starts a new page only when there's too little room left under it for a few rows of its table.
    # (keepWithNext would move a whole long table, leaving a page almost empty.)
    h2 = ParagraphStyle("h2free", parent=S["h2"], keepWithNext=0)
    widest = max((len(sheet_parts(ws)[1]) for ws in wb.worksheets), default=1)
    buf = BytesIO()
    doc = doc_for(buf, landscape_=widest > 7, title=title)
    width = doc.width
    story = [Paragraph(esc(title), S["h1"])]
    if subtitle:
        story.append(Paragraph(esc(subtitle), S["muted"]))
    story.append(Spacer(1, 4 * mm))
    first = True
    for ws in wb.worksheets:
        notes, head, body = sheet_parts(ws)
        if not head:
            continue
        if not first and len(body) > 25:
            story.append(PageBreak())
        first = False
        story.append(CondPageBreak(32 * mm))
        story.append(Paragraph(esc(ws.title), h2))
        for n in notes:
            story.append(Paragraph(esc(n), S["muted"]))
        if not body:
            story.append(Paragraph("Nothing to show.", S["muted"]))
            continue
        cols = len(head)
        font = 8.5 if cols <= 6 else 7.5 if cols <= 10 else 6.5 if cols <= 15 else 5.6
        story.append(table(head, body, width, total_row=str(body[-1][0]) == "Total", font=font))
    doc.build(story, onFirstPage=letterhead(title, subtitle), onLaterPages=letterhead(title, subtitle))
    return buf.getvalue()


# ---------- a school's statement ----------
def statement_pdf(st):
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    S = styles()
    s, m = st["school"], st["summary"]
    buf = BytesIO()
    title = f"Statement of account: {s['name']}"
    doc = doc_for(buf, title=title)
    width = doc.width
    story = [Paragraph("Statement of account", S["h1"]),
             Paragraph(f"As at {show(st['as_of'])}", S["muted"]), Spacer(1, 3 * mm)]

    who = [f"<b>{esc(s['name'])}</b>"]
    for line in [s["district"], s["contact"] and f"Attention: {s['contact']}", s["phone"] and f"Phone: {s['phone']}"]:
        if line:
            who.append(esc(line))
    if s["sellers"]:
        who.append(f"Served by {esc(', '.join(s['sellers']))}")
    big = lambda label, v, bad=False: Paragraph(  # noqa: E731
        f"<font size=7.5 color='{MUTED}'>{label}</font><br/><font size=13 color='{BAD if bad else INK}'><b>UGX {v:,}</b></font>", S["body"])
    box = Table([[Paragraph("<br/>".join(who), S["body"]),
                  Table([[big("BOUGHT", m["value"]), big("PAID", m["paid"])], [big("OWES", m["owes"], m["owes"] > 0), big("OVERDUE", m["overdue"], m["overdue"] > 0)]],
                        colWidths=[width * 0.27] * 2)]], colWidths=[width * 0.46, width * 0.54])
    box.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(LINE)),
                             ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FBFCFE")), ("TOPPADDING", (0, 0), (-1, -1), 6),
                             ("LEFTPADDING", (0, 0), (-1, -1), 7)]))
    story += [box, Spacer(1, 3 * mm)]

    facts = [f"{m['sales']:,} sale{'s' if m['sales'] != 1 else ''}, {m['copies']:,} copies"]
    lp = m["last_payment"]
    facts.append(f"last payment UGX {lp['amount']:,} on {show(lp['date'])} ({lp['method']})" if lp else "no payment yet")
    if m["owes"] > 0:
        a = m["ageing"]
        facts.append(f"oldest unpaid sale {m['oldest_unpaid_days']} days; owed under 30 days UGX {a['under_30']:,}, "
                     f"30–60 days UGX {a['30_60']:,}, over 60 days UGX {a['over_60']:,}")
    story.append(Paragraph(esc("; ".join(facts)) + ".", S["muted"]))
    p = st["promise"]
    if p:
        amt = f"UGX {p['promised_amount']:,}" if p["promised_amount"] else "payment"
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(f"<b>Promise {p['state'].lower()}:</b> {esc(amt)} by {show(p['promised_date'])} "
                               f"(“{esc(p['text'])}”, noted {show(p['date'])}). Paid since: UGX {p['paid_since']:,}.",
                               S["bad"] if p["state"] == "Broken" else S["body"]))

    story.append(Paragraph("Statement", S["h2"]))
    story.append(table(["Date", "Details", "Charged", "Paid", "Balance"],
                       [[x["date"], x["what"], x["charge"] or "", x["paid"] or "", x["balance"]] for x in st["lines"]]
                       + [["", "Balance owed", "", "", m["owes"]]],
                       width, numeric=[False, False, True, True, True], total_row=True, weights=[10, 52, 12, 12, 13]))

    unpaid = [x for x in st["sales"][::-1] if x["owes"] > 0]
    if unpaid:
        story.append(Paragraph("Unpaid sales", S["h2"]))
        story.append(table(["Sale date", "Exam", "Copies", "Value", "Paid", "Owes", "Pay by", "Delivery note"],
                           [[x["date"], x["exam"], x["copies"], x["value"], x["paid"], x["owes"],
                             (show(x["due"]) + (f" ({x['overdue_days']} days late)" if x["overdue_days"] else "")) if x["due"] else "Not agreed",
                             x["note_no"]] for x in unpaid] + [["Total", "", sum(x["copies"] for x in unpaid), sum(x["value"] for x in unpaid),
                                                                 sum(x["paid"] for x in unpaid), sum(x["owes"] for x in unpaid), "", ""]],
                           width, numeric=[False, False, True, True, True, True, False, False], total_row=True, font=7.5,
                           weights=[10, 26, 7, 10, 10, 10, 17, 10]))
    pays = [(x, q) for x in st["sales"][::-1] for q in x["payments"]]
    if pays:
        story.append(Paragraph("Payments received", S["h2"]))
        story.append(table(["Date", "For", "Amount", "How", "Reference", "Received by"],
                           [[q["date"], x["exam"], q["amount"], q["method"], q["ref"], q.get("collected_by") or q["by"]] for x, q in pays]
                           + [["Total", "", sum(q["amount"] for _, q in pays), "", "", ""]],
                           width, numeric=[False, False, True, False, False, False], total_row=True, font=7.5, weights=[10, 30, 11, 13, 15, 16]))
    story.append(Spacer(1, 6 * mm))
    pay_to = getattr(settings, "BUSINESS_PHONE", "")
    story.append(Paragraph(
        f"Please pay the balance of <b>UGX {m['owes']:,}</b>" + (f". Mobile money or enquiries: {esc(pay_to)}" if pay_to else "")
        + ". Ask for a receipt for every payment. If anything on this statement is wrong, tell us within 7 days." if m["owes"] > 0
        else "Thank you: this account is fully paid.", S["body"]))
    if st.get("only_mine"):
        story.append(Paragraph("This statement shows only the sales made by the sales person who printed it.", S["muted"]))
    draw = letterhead("Statement of account", s["name"])
    doc.build(story, onFirstPage=draw, onLaterPages=draw)
    return buf.getvalue()
