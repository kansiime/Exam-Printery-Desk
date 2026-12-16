"""What was done with an exam, class by class (Baby to P.7): ordered, printed, counted by the store,
issued to sales people, returned and sold, then every step with who did it and when.

A term exam is already one print order per class. Any other exam can carry an optional split by class
at each step; numbers entered without a split show on a "Not split by class" line, so totals always add up.
"""
from collections import defaultdict

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import LEVELS, Exam, ExamSeries, Issue, Level, PrintRun, Return, StoreReceipt, Visit
from .permissions import OWNER, roles

LABEL = dict(Level.choices)
STAGES = ["ordered", "printed", "counted", "issued", "returned", "sold"]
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
    for x in Issue.objects.filter(exam_id__in=ids).select_related("created_by", "sales"):
        e = by_id[x.exam_id]
        put("issued", e, x.qty, x.classes)
        step(x.created_at, _who(x), f"Issued to {x.sales.display_name}", x.qty, e, x.classes,
             "accepted" if x.accepted_at else "waiting for their count")
    for x in Return.objects.filter(exam_id__in=ids).select_related("created_by", "sales"):
        e = by_id[x.exam_id]
        put("returned", e, x.qty, x.classes)
        step(x.created_at, _who(x), f"Returned by {x.sales.display_name}", x.qty, e, x.classes)
    for v in Visit.objects.filter(exam_id__in=ids).select_related("sales", "school"):
        e = by_id[v.exam_id]
        put("sold", e, v.copies, v.classes)
        step(v.created_at, v.sales.display_name, f"Sold to {v.school.name}", v.copies, e, v.classes,
             f"paid UGX {v.paid:,} of {v.copies * v.price:,}")

    rows = []
    for code in LEVELS + [UNSPLIT]:
        if code in table and any(table[code].values()):
            rows.append({"level": code, "label": LABEL.get(code, "Not split by class"), **table[code]})
    totals = {s: sum(r[s] for r in rows) for s in STAGES}
    for r in rows + [totals]:
        r["in_store"] = r["counted"] - r["issued"] + r["returned"]
        r["with_sales"] = r["issued"] - r["returned"] - r["sold"]
    steps.sort(key=lambda s: s["at"])
    for s in steps:
        s["at"] = timezone.localtime(s["at"]).isoformat()
    return {"title": title, "subtitle": subtitle, "rows": rows, "totals": totals, "steps": steps}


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
