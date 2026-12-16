"""Term exams: BOT, MOT and EOT rounds with a print order for each class (Baby class to P.7).

Each class in an order becomes its own Exam, so printing, store counts, issuing, sales and every
fraud check work exactly as for any print order. Extra orders during the round (more copies for
some classes) become order 2, 3… of the same round. Baby class to P.3 share one price, P.4 to P.7
another.

Excel downloads show the round from many angles: by class, by price band, by order, printing jobs
with meter readings and paper, store stock, schools, and sales people. A second download compares
every round by class.
"""
from collections import defaultdict
from io import BytesIO

from django.db import transaction
from django.db.models import Max
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from .models import LEVELS, LOWER_LEVELS, Exam, ExamSeries, Level, Notification
from .notify import PRINTER, tell_roles
from .permissions import OWNER, roles
from .services import Ledger, meter_check

LABEL = dict(Level.choices)
BANDS = [("Baby class to P.3", LOWER_LEVELS), ("P.4 to P.7", set(LEVELS) - LOWER_LEVELS)]


def band_of(level):
    return BANDS[0][0] if level in LOWER_LEVELS else BANDS[1][0]


# ---------- figures ----------
FIGURES = ["ordered", "printed", "pages_printed", "sheets", "spoilt", "counted", "issued", "returned", "sold",
           "in_store", "with_sales", "value", "collected", "debt"]


def exam_figures(L, e):
    """One class of one order: copies, pages and paper, stock and money."""
    st = L.exam_stats(e)
    runs = [p for p in L.prints if p.exam_id == e.id and p.done_at]
    pages = sum(p.meter_pages or 0 for p in runs)
    return {"ordered": e.ordered_qty, "printed": st["printed"] or 0, "pages_printed": pages,
            "sheets": round(pages / (e.sides or 1)), "spoilt": sum(p.spoilt for p in runs),
            "counted": st["counted"] or 0, "issued": st["issued"], "returned": st["returned"], "sold": st["sold"],
            "in_store": st["in_store"], "with_sales": st["with_sales"], "value": st["value"],
            "collected": st["collected"], "debt": st["debt"], "status": "Closed" if e.closed_at else st["status"]}


def add_up(rows):
    return {k: sum(r[k] for r in rows) for k in FIGURES}


class SeriesFigures:
    """Everything about one round, worked out once from the ledger."""

    def __init__(self, series, L=None):
        self.s, self.L = series, L or Ledger()
        self.exams = sorted([e for e in self.L.exams.values() if e.series_id == series.id],
                            key=lambda e: (e.order_no, LEVELS.index(e.level) if e.level in LEVELS else 99, e.id))
        self.figs = {e.id: exam_figures(self.L, e) for e in self.exams}
        ids = {e.id for e in self.exams}
        self.visits = [v for v in self.L.visits if v.exam_id in ids]

    def by_class(self):
        out = []
        for lv in LEVELS + [""]:
            es = [e for e in self.exams if e.level == lv]
            if es:
                out.append({"level": lv, "label": LABEL.get(lv, "Other"), "band": band_of(lv), "orders": len(es),
                            "price": self.s.price_for(lv), **add_up([self.figs[e.id] for e in es])})
        return out

    def by_band(self):
        return [{"band": name, **add_up([self.figs[e.id] for e in self.exams if e.level in levels])}
                for name, levels in BANDS if any(e.level in levels for e in self.exams)]

    def orders(self):
        out = defaultdict(list)
        for e in self.exams:
            out[e.order_no].append(e)
        return [{"order_no": n, "created_at": min(e.created_at for e in es), "by": self.L.name(es[0].created_by_id),
                 "exams": [{"id": e.id, "name": e.name, "level": e.level, "label": LABEL.get(e.level, e.name), "pages": e.pages,
                            "price": e.price, **self.figs[e.id]} for e in es],
                 "totals": add_up([self.figs[e.id] for e in es])} for n, es in sorted(out.items())]

    def paid(self, v):
        return v.paid + sum(p.amount for p in self.L.payments if p.visit_id == v.id)

    def summary(self):
        s = self.s
        return {"id": s.id, "kind": s.kind, "kind_label": s.get_kind_display(), "term": s.term, "year": s.year, "title": s.title,
                "lower_price": s.lower_price, "upper_price": s.upper_price, "exam_date": s.exam_date, "note": s.note,
                "created_at": s.created_at, "orders_count": len({e.order_no for e in self.exams}),
                "state": "closed" if s.closed_at else "closing" if s.closing_started_at else "open", "closed_at": s.closed_at,
                "totals": add_up(list(self.figs.values())), "classes": self.by_class()}


# ---------- API ----------
class LineSerializer(serializers.Serializer):
    level = serializers.ChoiceField(choices=Level.choices)
    qty = serializers.IntegerField(min_value=0)
    pages = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)  # no longer asked


class OrderSerializer(serializers.Serializer):
    lines = LineSerializer(many=True)
    sides = serializers.ChoiceField(choices=[1, 2], default=1)
    numbered = serializers.BooleanField(default=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")

    def validate_lines(self, lines):
        lines = [x for x in lines if x["qty"] > 0]
        if not lines:
            raise serializers.ValidationError("Enter the number of copies for at least one class.")
        if len({x["level"] for x in lines}) != len(lines):
            raise serializers.ValidationError("Each class can appear only once in an order.")
        return lines


class SeriesSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExamSeries
        fields = ["id", "kind", "name", "term", "year", "lower_price", "upper_price", "exam_date", "note"]
        # Prices come from Settings when the order doesn't give them.
        extra_kwargs = {"lower_price": {"required": False}, "upper_price": {"required": False}}

    def validate_year(self, year):
        if not 2000 <= year <= 2100:
            raise serializers.ValidationError("Enter the year, e.g. 2027.")
        return year

    def validate(self, data):
        kind, term, year = (data.get(k, getattr(self.instance, k, None)) for k in ("kind", "term", "year"))
        name = " ".join(str(data.get("name", getattr(self.instance, "name", "")) or "").split())
        if kind == ExamSeries.Kind.OTHER:
            if len(name) < 2:
                raise serializers.ValidationError({"name": "Give the exam a name, e.g. Mock 1 or Weekly test 3."})
            data["name"] = name
            dupes = ExamSeries.objects.filter(kind=kind, term=term, year=year, name__iexact=name)
        else:
            data["name"] = ""
            dupes = ExamSeries.objects.filter(kind=kind, term=term, year=year)
        if self.instance:
            dupes = dupes.exclude(pk=self.instance.pk)
        if dupes.exists():
            label = f"{name} Term {term} {year}" if kind == ExamSeries.Kind.OTHER else f"{kind} Term {term} {year}"
            raise serializers.ValidationError(f"{label} already exists. Add an extra order to it instead.")
        if self.instance is None:
            from .branch_settings import term_prices
            lower, upper = term_prices(kind)
            data.setdefault("lower_price", lower)
            data.setdefault("upper_price", upper)
            if data["lower_price"] is None or data["upper_price"] is None:
                what = "other exam" if kind == ExamSeries.Kind.OTHER else kind
                raise serializers.ValidationError(f"Set the {what} prices per copy in Settings first.")
        return data


def place_order(series, order, user):
    """Create one print order (Exam) per class, as order number n of the round."""
    n = (Exam.all_objects.filter(series=series).aggregate(n=Max("order_no"))["n"] or 0) + 1
    made = []
    for x in sorted(order["lines"], key=lambda x: LEVELS.index(x["level"])):
        name = f"{series.title} · {LABEL[x['level']]}" + (f" (order {n})" if n > 1 else "")
        made.append(Exam.objects.create(
            series=series, level=x["level"], order_no=n, name=name, ordered_qty=x["qty"], pages=x.get("pages"),
            price=series.price_for(x["level"]), sides=order["sides"], numbered=order["numbered"],
            exam_date=series.exam_date, note=order.get("note", ""), created_by=user))
    copies = sum(e.ordered_qty for e in made)
    classes = ", ".join(f"{LABEL[e.level]} {e.ordered_qty:,}" for e in made)
    tell_roles([PRINTER], f"New print order: {series.title}" + (f" (order {n})" if n > 1 else ""),
               f"{copies:,} copies for {len(made)} class(es): {classes}. {order.get('note', '')}".strip(), "/print", Notification.Level.ACTION)
    return n, made


class SeriesViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = SeriesSerializer
    permission_classes = [roles(OWNER)]
    http_method_names = ["get", "post", "patch"]

    def get_queryset(self):
        return ExamSeries.objects.order_by("-year", "-term", "-created_at")

    def list(self, request, *args, **kwargs):
        L = Ledger()
        return Response([SeriesFigures(s, L).summary() for s in self.get_queryset()])

    def retrieve(self, request, *args, **kwargs):
        f = SeriesFigures(self.get_object())
        return Response({**f.summary(), "bands": f.by_band(), "orders": f.orders()})

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        ser = SeriesSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        order = OrderSerializer(data=request.data)
        order.is_valid(raise_exception=True)
        series = ser.save(created_by=request.user)
        place_order(series, order.validated_data, request.user)
        return Response({"id": series.id, "title": series.title}, status=201)

    @transaction.atomic
    def perform_update(self, serializer):
        series = serializer.save()
        # New prices apply to the round's open print orders; sales already made keep their price.
        for e in Exam.objects.filter(series=series, closed_at__isnull=True):
            price = series.price_for(e.level)
            if e.price != price:
                e.price = price
                e.save(update_fields=["price"])

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def order(self, request, pk=None):
        """An extra order during the round, for some classes."""
        series = self.get_object()
        if series.closed_at:
            return Response({"detail": f"{series.title} is closed. Reopen it to add an order."}, status=400)
        order = OrderSerializer(data=request.data)
        order.is_valid(raise_exception=True)
        n, made = place_order(series, order.validated_data, request.user)
        return Response({"order_no": n, "exams": [e.id for e in made]}, status=201)

    @action(detail=True, methods=["get"])
    def excel(self, request, pk=None):
        series = self.get_object()
        return xlsx(series_workbook(SeriesFigures(series)), f"{series.title.replace(' ', '-')}.xlsx", request,
                    f"{series.title}: printing, store, sales and debts", series.get_kind_display())


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def all_series_excel(request):
    """Every round side by side, class by class. ?year=2027 for one year."""
    qs = ExamSeries.objects.order_by("year", "term", "kind")
    year = request.query_params.get("year")
    if year and year.isdigit():
        qs = qs.filter(year=int(year))
    L = Ledger()
    return xlsx(compare_workbook([SeriesFigures(s, L) for s in qs]), f"term-exams{'-' + year if year else ''}.xlsx", request,
                f"Every term exam compared{' in ' + year if year else ''}", "Each exam round, class by class")


# ---------- Excel ----------
HEAD = {"ordered": "Copies ordered", "printed": "Copies printed", "pages_printed": "Pages printed (meter)",
        "sheets": "Sheets of paper", "spoilt": "Spoilt sheets", "counted": "Counted by store", "issued": "Issued to sales",
        "returned": "Returned", "sold": "Sold to schools", "in_store": "In store now", "with_sales": "With sales people",
        "value": "Sales value (UGX)", "collected": "Collected (UGX)", "debt": "Schools owe (UGX)"}


class Book:
    def __init__(self):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        self.wb, self.first = Workbook(), True
        self.head_font, self.head_fill, self.bold = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2153E0"), Font(bold=True)

    NO_SUM = ("Price (UGX)", "Order", "Pages per copy", "Pages per copy (from the meter)", "Meter before", "Meter after", "Price B–P.3", "Price P.4–P.7", "Price", "Orders")

    def sheet(self, title, headers, rows, total=False, note=None, no_sum=NO_SUM):
        from openpyxl.utils import get_column_letter
        ws = self.wb.active if self.first else self.wb.create_sheet()
        self.first = False
        ws.title = title[:31]
        if note:
            ws.append([note])
            ws.append([])
        ws.append(headers)
        head_row = ws.max_row
        for c in ws[head_row]:
            c.font, c.fill = self.head_font, self.head_fill
        for row in rows:
            ws.append(row)
        if total and rows:
            def total_of(i):
                nums = [r[i] for r in rows if isinstance(r[i], (int, float)) and not isinstance(r[i], bool)]
                return sum(nums) if nums and headers[i] not in no_sum else ""
            ws.append(["Total"] + [total_of(i) for i in range(1, len(headers))])
            for c in ws[ws.max_row]:
                c.font = self.bold
        for i, h in enumerate(headers, 1):
            width = max([len(str(h))] + [len(str(r[i - 1])) for r in rows if i - 1 < len(r)] + [8])
            ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 50)
        ws.freeze_panes = ws.cell(row=head_row + 1, column=2)
        for row in ws.iter_rows(min_row=head_row + 1):
            for c in row:
                if isinstance(c.value, int) and c.column > 1:
                    c.number_format = "#,##0"
        return ws


def series_workbook(f):
    b, s, L = Book(), f.s, f.L
    t = add_up(list(f.figs.values()))
    b.sheet("Summary", ["Item", "Value"], [
        ["Exam", s.title], ["Type", s.get_kind_display()], ["Exam date", s.exam_date or ""],
        ["Price Baby class to P.3 (UGX)", s.lower_price], ["Price P.4 to P.7 (UGX)", s.upper_price],
        ["Orders", len({e.order_no for e in f.exams})], ["Classes", len({e.level for e in f.exams})],
        *[[HEAD[k], t[k]] for k in FIGURES], ["Downloaded", timezone.localtime().strftime("%d %b %Y %H:%M")]])
    cls = f.by_class()
    b.sheet("By class", ["Class", "Price band", "Price (UGX)", "Orders"] + [HEAD[k] for k in FIGURES],
            [[c["label"], c["band"], c["price"], c["orders"]] + [c[k] for k in FIGURES] for c in cls], total=True)
    b.sheet("By price band", ["Price band"] + [HEAD[k] for k in FIGURES],
            [[r["band"]] + [r[k] for k in FIGURES] for r in f.by_band()], total=True)
    rows = []
    for o in f.orders():
        for e in o["exams"]:
            rows.append([o["order_no"], timezone.localtime(o["created_at"]).strftime("%d %b %Y"), o["by"], e["label"],
                         e["ordered"], e["printed"], e["pages_printed"], e["sheets"], e["spoilt"], e["counted"], e["status"]])
    b.sheet("By order", ["Order", "Date", "Ordered by", "Class", "Copies ordered", "Copies printed",
                         "Pages printed (meter)", "Sheets of paper", "Spoilt sheets", "Counted by store", "Status"], rows, total=True)
    exams = {e.id: e for e in f.exams}
    jobs = []
    for p in sorted((p for p in L.prints if p.exam_id in exams), key=lambda p: p.started_at):
        e = exams[p.exam_id]
        m = meter_check(e, p)
        expected = m["expected"]
        jobs.append([timezone.localtime(p.started_at).strftime("%d %b %Y %H:%M"),
                     timezone.localtime(p.done_at).strftime("%d %b %Y %H:%M") if p.done_at else "Not finished",
                     LABEL.get(e.level, e.name), e.order_no, p.machine, L.name(p.created_by_id), "" if p.meter_before is None else p.meter_before, p.meter_after or "",
                     p.meter_pages or 0, expected if expected is not None else "", (p.meter_pages - expected) if expected is not None and p.meter_pages is not None else "",
                     p.qty or 0, p.spoilt, round((p.meter_pages or 0) / (e.sides or 1)), m["per_copy"] or "", m["problem"] or ("OK" if p.done_at else "")])
    b.sheet("Printing jobs", ["Started", "Finished", "Class", "Order", "Copier", "Printer", "Meter before", "Meter after",
                              "Pages printed", "Pages expected", "Extra pages", "Copies printed", "Spoilt sheets", "Sheets of paper",
                              "Pages per copy (from the meter)", "Check"], jobs, total=True,
            no_sum=Book.NO_SUM + ("Pages per copy (from the meter)",))
    b.sheet("Store", ["Class", "Order", "Counted by store", "Issued to sales", "Returned", "Sold", "In store now", "With sales people"],
            [[LABEL.get(e.level, e.name), e.order_no] + [f.figs[e.id][k] for k in ("counted", "issued", "returned", "sold", "in_store", "with_sales")]
             for e in f.exams], total=True)
    term_close_sheets(b, s, L)
    levels = [c["level"] for c in cls]
    level_of = {e.id: e.level for e in f.exams}

    def pivot(key):
        out = defaultdict(lambda: {"copies": defaultdict(int), "value": 0, "paid": 0, "debt": 0, "obj": None})
        for v in f.visits:
            r = out[key(v)]
            r["copies"][level_of[v.exam_id]] += v.copies
            r["value"] += L.visit_value(v)
            r["paid"] += f.paid(v)
            r["debt"] += L.visit_debt(v)
            r["obj"] = v
        return out

    schools = pivot(lambda v: v.school_id)
    b.sheet("Schools", ["School", "District", "Phone"] + [LABEL[x] if x else "Other" for x in levels] + ["Total copies", "Value (UGX)", "Paid (UGX)", "Owes (UGX)"],
            [[r["obj"].school.name, r["obj"].school.district, r["obj"].school.phone] + [r["copies"].get(x, 0) for x in levels]
             + [sum(r["copies"].values()), r["value"], r["paid"], r["debt"]]
             for r in sorted(schools.values(), key=lambda r: r["obj"].school.name.lower())], total=True,
            note="Copies sold to each school, class by class")
    people = pivot(lambda v: v.sales_id)
    b.sheet("Sales people", ["Sales person", "Schools"] + [LABEL[x] if x else "Other" for x in levels] + ["Total copies", "Value (UGX)", "Collected (UGX)", "Owed by schools (UGX)"],
            [[L.name(uid), len({v.school_id for v in f.visits if v.sales_id == uid})] + [r["copies"].get(x, 0) for x in levels]
             + [sum(r["copies"].values()), r["value"], r["paid"], r["debt"]] for uid, r in sorted(people.items(), key=lambda kv: L.name(kv[0]))],
            total=True, note="Copies each sales person sold, class by class")
    today = timezone.localdate()
    debts = sorted((v for v in f.visits if L.visit_debt(v) > 0), key=lambda v: (v.school.name.lower(), v.date))
    b.sheet("Debts", ["School", "Contact", "Phone", "Class", "Order", "Sale date", "Copies", "Value (UGX)", "Paid (UGX)", "Owes (UGX)",
                      "Promised by", "Days since sale", "Overdue", "Sold by"],
            [[v.school.name, v.school.contact, v.school.phone, LABEL.get(level_of[v.exam_id], ""), exams[v.exam_id].order_no, v.date, v.copies,
              L.visit_value(v), f.paid(v), L.visit_debt(v), v.due or "", (today - v.date).days, "Yes" if v.due and v.due < today else "No",
              L.name(v.sales_id)] for v in debts], total=True, no_sum=Book.NO_SUM + ("Days since sale",),
            note=f"Schools that still owe for {s.title}, on {today:%d %b %Y}")
    held = []
    for uid in sorted({x.sales_id for x in L.issues if x.exam_id in exams}, key=L.name):
        for e in f.exams:
            iss = [x for x in L.issues if x.exam_id == e.id and x.sales_id == uid]
            if not iss:
                continue
            accepted = sum(x.qty for x in iss if x.accepted_at)
            returned = sum(x.qty for x in L.returns if x.exam_id == e.id and x.sales_id == uid)
            sold = sum(v.copies for v in f.visits if v.exam_id == e.id and v.sales_id == uid)
            held.append([L.name(uid), LABEL.get(e.level, e.name), e.order_no, sum(x.qty for x in iss), accepted,
                         sum(x.qty for x in iss if not x.accepted_at),
                         sum(x.count_tries - (1 if x.accepted_at else 0) for x in iss),
                         returned, sold, accepted - returned - sold])
    b.sheet("Copies with sales people", ["Sales person", "Class", "Order", "Issued by store", "Counted and accepted by sales person",
                                         "Waiting for their count", "Wrong counts before it matched", "Returned", "Sold", "Holding now"],
            held, total=True, note="Every copy a sales person took: they count it themselves before it is theirs")
    b.sheet("Sales", ["Date", "School", "Class", "Order", "Sold by", "Copies", "Price", "Value", "Paid", "Owes", "Delivery note", "Serials"],
            [[v.date, v.school.name, LABEL.get(level_of[v.exam_id], ""), exams[v.exam_id].order_no, L.name(v.sales_id), v.copies, v.price,
              L.visit_value(v), f.paid(v), L.visit_debt(v), v.note_no, v.serials] for v in sorted(f.visits, key=lambda v: (v.date, v.id))])
    return b.wb


def term_close_sheets(b, s, L):
    """Close of term: every copy from printer to store to schools, and what still stops it closing."""
    from .term_close import term_check
    r = s.close_report if s.closed_at and s.close_report else term_check(s, L)
    when_ = lambda x: timezone.localtime(parse_datetime(x) if isinstance(x, str) else x).strftime("%d %b %Y %H:%M")  # noqa: E731
    if s.closed_at:
        note = f"Closed on {when_(s.closed_at)} by {r.get('closed_by', '')}." + (f" Note: {s.close_note}" if s.close_note else "")
    elif s.closing_started_at:
        note = f"Closing since {when_(s.closing_started_at)}: {len(r['blockers'])} thing(s) still to do before it can close."
    else:
        note = "Still open. Start closing on the Term exams screen when the term's selling is done."
    b.sheet("Term close", ["Class", "Order", "Copies ordered", "Printed", "Printed by", "Counted by store", "Counted by",
                           "Lost between printer and store", "Sold", "With sales people", "Should be left in store",
                           "Final count of copies left", "Final count by", "Missing from store"],
            [[x["label"].split(" (order")[0], x["order_no"], x["ordered"], x["printed"], x["printer"], x["counted"], x["counted_by"],
              x["lost_before_store"], x["sold"], x["with_sales"], x["leftover_expected"],
              x["leftover_counted"] if x["leftover_counted"] is not None else "Not counted", x["leftover_counted_by"], x["missing_in_store"]]
             for x in r["rows"]], total=True, note=note)
    items = [["Must be done", x["what"], x["who"], x["detail"]] for x in r["blockers"]]
    items += [["Copies not accounted for" + (" (accepted)" if s.closed_at else ""), g["what"], ", ".join(g["people"]), g["detail"]] for g in r["gaps"]]
    items += [["School still owes", f"{d['school']}: {d['class']}", d["sold_by"], f"Owes UGX {d['owes']:,}" + (f", promised by {d['due']}" if d["due"] else "")]
              for d in r["debts"]]
    if not items:
        items = [["Nothing", "Every copy and every shilling is accounted for", "", ""]]
    b.sheet("Close checklist", ["Type", "What", "Who", "Detail"], items,
            note="What stops this exam closing, copies not accounted for (named against the people involved), and debts carried forward")


def compare_workbook(all_figs):
    b = Book()
    head = ["Exam"] + [LABEL[x] for x in LEVELS] + ["Total"]

    def matrix(key):
        rows = []
        for f in all_figs:
            per = {c["level"]: c[key] for c in f.by_class()}
            rows.append([f.s.title] + [per.get(x, 0) for x in LEVELS] + [sum(per.values())])
        return rows

    b.sheet("Summary", ["Exam", "Type", "Date", "Orders", "Price B–P.3", "Price P.4–P.7"] + [HEAD[k] for k in FIGURES],
            [[f.s.title, f.s.get_kind_display(), f.s.exam_date or "", len({e.order_no for e in f.exams}), f.s.lower_price, f.s.upper_price]
             + [add_up(list(f.figs.values()))[k] for k in FIGURES] for f in all_figs], total=True)
    for key, title in [("printed", "Copies printed"), ("pages_printed", "Pages printed"), ("sheets", "Sheets of paper"), ("ordered", "Copies ordered"),
                       ("sold", "Copies sold"), ("value", "Sales value"), ("collected", "Money collected"), ("debt", "Schools owe")]:
        b.sheet(title, head, matrix(key), total=True, note=f"{title}, each exam round by class")
    by_kind = defaultdict(lambda: defaultdict(int))
    for f in all_figs:
        for c in f.by_class():
            by_kind[f"{f.s.kind} {f.s.year}"][c["level"]] += c["printed"]
    b.sheet("By kind and year", head, [[k] + [v.get(x, 0) for x in LEVELS] + [sum(v.values())] for k, v in sorted(by_kind.items())],
            total=True, note="Copies printed for each kind of exam in each year, by class")
    return b.wb


def xlsx(wb, filename, request=None, title="", subtitle=""):
    """The workbook as an Excel download, or as a PDF when the request asks ?file=pdf."""
    from .pdf import pdf_response, wants_pdf, workbook_pdf
    if wants_pdf(request):
        return pdf_response(workbook_pdf(wb, title or filename.rsplit(".", 1)[0].replace("-", " "), subtitle), filename.rsplit(".", 1)[0] + ".pdf")
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp

