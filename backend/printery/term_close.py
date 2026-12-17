"""Close of term: a BOT, MOT or EOT closes only when every copy and every shilling is accounted for.

1. The manager starts closing. Store keepers are asked for a final blind count of the copies left in
   the store; sales people are asked to return their copies and hand over their cash.
2. The check lists what still blocks closing (each item names the person who must act) and the gaps
   that can no longer be fixed (copies lost between printer and store, or missing from the store),
   each named against the people responsible.
3. The manager closes it. With gaps, they must accept them with a written note. Every class and order
   of the exam is then locked. Debts stay open and can still be collected.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from accounts.models import User

from .models import Exam, ExamSeries, LeftoverCount, Notification, Visit
from .notify import OWNER, STORE, people, tell
from .permissions import roles
from .services import Ledger, ugx

LEVEL_ORDER = ["B", "M", "T", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]


def label_of(e):
    from .series import LABEL
    return f"{LABEL.get(e.level, e.name)} (order {e.order_no})" if e.series_id else e.name


def series_exams(series, L):
    return sorted([e for e in L.exams.values() if e.series_id == series.id],
                  key=lambda e: (e.order_no, LEVEL_ORDER.index(e.level) if e.level in LEVEL_ORDER else 99, e.id))


def latest_counts(exam_ids):
    out = {}
    for c in LeftoverCount.objects.filter(exam_id__in=exam_ids).order_by("created_at", "id"):
        out[c.exam_id] = c
    return out


def leftover_state(count, in_store):
    """'to_count', 'count_again' (stock moved since the count), or 'done'."""
    if count is None:
        return "to_count"
    return "done" if count.expected == in_store else "count_again"


def term_check(series, L=None):
    L = L or Ledger()
    exams = series_exams(series, L)
    ids = {e.id for e in exams}
    counts = latest_counts(ids)
    blockers, gaps, rows = [], [], []
    stores = ", ".join(u.display_name for u in L.staff(User.Role.STORE)) or "the store keeper"

    def block(what, who, detail, link):
        blockers.append({"what": what, "who": who, "detail": detail, "link": link})

    for e in exams:
        st = L.exam_stats(e)
        run, receipt = L.print_for(e.id), L.receipt_for(e.id)
        open_run = next((p for p in L.prints if p.exam_id == e.id and not p.done_at), None)
        name = label_of(e)
        printer = L.name(run.created_by_id) if run else ""
        counter = L.name(receipt.created_by_id) if receipt else ""
        if open_run:
            block(f"{name}: printing was started but never finished", L.name(open_run.created_by_id),
                  "Finish the printing job with the meter reading, or cancel it.", "/print")
        elif not run:
            block(f"{name}: never printed", "Manager", "Print it, or cancel this order if it is no longer needed.", "/owner/series?tab=exams")
        elif not receipt:
            block(f"{name}: printed but the store never counted it", stores, "Fold and count the copies, then confirm the count.", "/store")
        for x in L.issues:
            if x.exam_id == e.id and not x.accepted_at:
                block(f"{name}: {L.name(x.sales_id)} hasn't counted copies the store gave them", L.name(x.sales_id),
                      "Count the copies and enter the number, or the store cancels the issue." +
                      (" Their last count didn't match." if x.disputed else ""), "/field/copies")
        for uid in sorted({x.sales_id for x in L.issues if x.exam_id == e.id}, key=L.name):
            holding = L.sales_stats(uid)["per_exam"].get(e.id, 0)
            if holding > 0:
                block(f"{name}: {L.name(uid)} still holds {holding:,} copies", L.name(uid),
                      "Return them to the store, or record the schools they were sold to.", "/field")
            elif holding < 0:
                block(f"{name}: {L.name(uid)} recorded {-holding:,} more copies sold than they were given", L.name(uid),
                      "Check the sales they recorded and correct the wrong one.", "/owner/history")
        for v in L.visits:
            if v.exam_id == e.id and v.price_status == Visit.PriceStatus.PENDING:
                block(f"{name}: a discount for {v.school.name} is waiting for approval", "Manager", "Approve or reject it.", "/owner")

        printed, counted = st["printed"] or 0, st["counted"] or 0
        lost_before_store = printed - counted if run and receipt else 0
        if lost_before_store:
            gaps.append({"what": f"{name}: printed {printed:,}, the store counted {counted:,}",
                         "copies": lost_before_store, "people": [p for p in (printer, counter) if p],
                         "detail": f"{abs(lost_before_store):,} copies {'missing' if lost_before_store > 0 else 'extra'} between printing ({printer}) and the store count ({counter})."})
        c = counts.get(e.id)
        state = leftover_state(c, st["in_store"]) if receipt else "not_needed"
        if state == "to_count":
            block(f"{name}: final count of copies left in the store not done", stores, "Count the copies left and enter the number.", "/store")
        elif state == "count_again":
            block(f"{name}: copies moved in or out of the store after the final count", stores, "Count the copies left again.", "/store")
        missing_in_store = (c.expected - c.counted) if state == "done" else 0
        if missing_in_store:
            gaps.append({"what": f"{name}: the store should have {c.expected:,} left, {L.name(c.created_by_id)} counted {c.counted:,}",
                         "copies": missing_in_store, "people": [L.name(c.created_by_id)],
                         "detail": f"{abs(missing_in_store):,} copies {'missing from' if missing_in_store > 0 else 'extra in'} the store, counted by {L.name(c.created_by_id)}."})
        rows.append({"exam": e.id, "label": name, "level": e.level, "order_no": e.order_no, "ordered": e.ordered_qty,
                     "printed": printed, "printer": printer, "counted": counted, "counted_by": counter,
                     "lost_before_store": lost_before_store, "sold": st["sold"], "with_sales": st["with_sales"],
                     "leftover_expected": st["in_store"], "leftover_counted": c.counted if c and state == "done" else None,
                     "leftover_counted_by": L.name(c.created_by_id) if c else "", "leftover_state": state,
                     "missing_in_store": missing_in_store, "value": st["value"], "collected": st["collected"], "debt": st["debt"]})

    # Money: everyone who sold this exam must have handed over their cash; the store must hand it on, and the manager confirm it.
    sellers = sorted({v.sales_id for v in L.visits if v.exam_id in ids}, key=L.name)
    for uid in sellers:
        held = L.sales_stats(uid)["cash_held"]
        if held > 0:
            block(f"{L.name(uid)} still holds {ugx(held)} in cash", L.name(uid), "Hand the cash to the store keeper.", "/field")
    for k in L.store_keepers():
        if k["held"] > 0:
            block(f"{k['name']} (store) still holds {ugx(k['held'])} in cash", k["name"], "Hand the cash to the manager.", "/cash")
    unconfirmed = [h for h in L.handovers if not h.confirmed_at]
    if unconfirmed:
        block(f"{len(unconfirmed)} cash handover{'s' if len(unconfirmed) > 1 else ''} to the manager not confirmed "
              f"({ugx(sum(h.amount for h in unconfirmed))})", "Manager", "Confirm each handover you received, or say it wasn't received.", "/cash")

    debts = [{"school": v.school.name, "phone": v.school.phone, "class": label_of(L.exams[v.exam_id]), "owes": L.visit_debt(v),
              "due": v.due, "sold_by": L.name(v.sales_id)} for v in L.visits if v.exam_id in ids and L.visit_debt(v) > 0]
    debts.sort(key=lambda d: (d["school"].lower(), d["class"]))
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    copies = {k: total(k) for k in ("ordered", "printed", "counted", "lost_before_store", "sold", "with_sales", "leftover_expected", "missing_in_store")}
    copies["leftover_counted"] = sum(r["leftover_counted"] or 0 for r in rows)
    return {"id": series.id, "title": series.title, "state": state_of(series),
            "closing_started_at": series.closing_started_at, "closing_started_by": L.name(series.closing_started_by_id) if series.closing_started_by_id else "",
            "closed_at": series.closed_at, "closed_by": L.name(series.closed_by_id) if series.closed_by_id else "", "close_note": series.close_note,
            "ready": not blockers, "blockers": blockers, "gaps": gaps, "rows": rows, "copies": copies,
            "money": {"value": total("value"), "collected": total("collected"), "debt": total("debt")},
            "debts": debts, "checked_at": timezone.now()}


def state_of(series):
    return "closed" if series.closed_at else "closing" if series.closing_started_at else "open"


def json_safe(report):
    import json

    from rest_framework.utils.encoders import JSONEncoder
    return json.loads(json.dumps(report, cls=JSONEncoder))


@api_view(["GET", "POST"])
@permission_classes([roles(OWNER)])
def close_series(request, series_id):
    """GET: the close-of-term check. POST {action: start | close | reopen, note, accept_gaps}."""
    series = ExamSeries.objects.filter(pk=series_id).first()
    if not series:
        return Response(status=404)
    if request.method == "GET":
        if series.closed_at and series.close_report:
            return Response({**series.close_report, "state": "closed", "closed_at": series.closed_at, "close_note": series.close_note,
                             "closed_by": series.closed_by.display_name if series.closed_by else ""})
        return Response(term_check(series))

    action, note = request.data.get("action"), str(request.data.get("note") or "").strip()
    me = request.user.display_name
    if action == "start":
        if series.closed_at:
            return Response({"detail": "This exam is already closed."}, status=400)
        if not series.closing_started_at:
            series.closing_started_at, series.closing_started_by = timezone.now(), request.user
            series.save(update_fields=["closing_started_at", "closing_started_by"])
        L = Ledger()
        ids = {e.id for e in series_exams(series, L)}
        tell(people(STORE), f"Final count for {series.title}",
             "Count the copies of each class left in the store and enter the numbers. Don't look at any list: count what is there.",
             "/store", Notification.Level.ACTION)
        sellers = {x.sales_id for x in L.issues if x.exam_id in ids} | {v.sales_id for v in L.visits if v.exam_id in ids}
        to_tell = [L.users[u] for u in sellers if u in L.users]
        if to_tell:
            tell(to_tell, f"{series.title} is closing",
                 "Return every copy you still have to the store, record any sales, and hand over all your cash.", "/field", Notification.Level.ACTION)
        return Response(term_check(series, L))

    if action == "close":
        if series.closed_at:
            return Response({"detail": "This exam is already closed."}, status=400)
        if not series.closing_started_at:
            return Response({"detail": "Start closing first, so the store does its final count."}, status=400)
        report = term_check(series)
        if report["blockers"]:
            return Response({"detail": f"{len(report['blockers'])} thing{'s' if len(report['blockers']) > 1 else ''} must be done before closing.",
                             "blockers": report["blockers"]}, status=400)
        if report["gaps"] and (request.data.get("accept_gaps") is not True or len(note) < 10):
            return Response({"detail": "Some copies are not accounted for. Write what happened (at least 10 letters) and accept the gaps to close.",
                             "gaps": report["gaps"]}, status=400)
        now = timezone.now()
        with transaction.atomic():
            series.closed_at, series.closed_by, series.close_note = now, request.user, note
            report.update({"state": "closed", "closed_at": now, "closed_by": me, "close_note": note})
            series.close_report = json_safe(report)
            series.save(update_fields=["closed_at", "closed_by", "close_note", "close_report"])
            Exam.objects.filter(series=series, closed_at__isnull=True).update(closed_at=now, closed_by=request.user)
        if report["gaps"]:
            body = " ".join(g["detail"] for g in report["gaps"]) + f" {me} accepted this: {note}"
            tell(people(OWNER, level=Notification.Level.URGENT), f"{series.title} closed with copies not accounted for", body,
                 "/owner/series?tab=exams", Notification.Level.URGENT, exclude=request.user)
        else:
            c = report["copies"]
            tell(people(OWNER), f"{series.title} closed: every copy accounted for",
                 f"{c['sold']:,} sold, {c['leftover_counted']:,} left in the store. Schools owe {ugx(report['money']['debt'])}.",
                 "/owner/series?tab=exams", exclude=request.user)
        return Response(series.close_report)

    if action == "reopen":
        if not series.closed_at:
            return Response({"detail": "This exam is not closed."}, status=400)
        if len(note) < 10:
            return Response({"note": "Say why you are reopening it (at least 10 letters)."}, status=400)
        with transaction.atomic():
            Exam.objects.filter(series=series, closed_at=series.closed_at).update(closed_at=None, closed_by=None)
            stamp = timezone.localtime().strftime("%d %b %Y %H:%M")
            series.close_note = f"{series.close_note}\nReopened by {me} on {stamp}: {note}".strip()
            series.closed_at, series.closed_by = None, None
            series.save(update_fields=["closed_at", "closed_by", "close_note"])
        tell(people(OWNER, level=Notification.Level.URGENT), f"{me} reopened {series.title}", note, "/owner/series?tab=exams",
             Notification.Level.URGENT, exclude=request.user)
        return Response(term_check(series))
    return Response({"action": "Choose start, close or reopen."}, status=400)


@api_view(["GET", "POST"])
@permission_classes([roles(STORE)])
def leftover_counts(request):
    """The store keeper's final blind count of copies left, for term exams that are closing."""
    L = Ledger()
    closing = ExamSeries.objects.filter(closing_started_at__isnull=False, closed_at__isnull=True).order_by("year", "term")
    if request.method == "GET":
        out = []
        for s in closing:
            exams = [e for e in series_exams(s, L) if L.receipt_for(e.id)]
            counts = latest_counts({e.id for e in exams})
            out.append({"id": s.id, "title": s.title, "exams": [
                {"exam": e.id, "label": label_of(e), "state": leftover_state(counts.get(e.id), L.exam_stats(e)["in_store"]),
                 "counted_by": L.name(counts[e.id].created_by_id) if e.id in counts else ""} for e in exams]})
        return Response(out)

    exam = Exam.objects.filter(pk=request.data.get("exam"), series__in=closing).first()
    if not exam or not L.receipt_for(exam.id):
        return Response({"exam": "That class isn't waiting for a final count."}, status=400)
    try:
        counted = int(request.data.get("counted"))
        assert counted >= 0
    except (TypeError, ValueError, AssertionError):
        return Response({"counted": "Count the copies left and enter the number."}, status=400)
    expected = L.exam_stats(exam)["in_store"]
    LeftoverCount.objects.create(exam=exam, counted=counted, expected=expected, created_by=request.user)
    name = f"{exam.series.title} · {label_of(exam)}"
    if counted == expected:
        tell(people(OWNER), f"{request.user.display_name} did the final count of {name}", "It matches the records.", "/owner/series?tab=exams",
             exclude=request.user)
        return Response({"matched": True})
    diff = expected - counted
    tell(people(OWNER, level=Notification.Level.URGENT), f"Final count doesn't match: {name}",
         f"The store should have {expected:,} copies left; {request.user.display_name} counted {counted:,} "
         f"({abs(diff):,} {'missing' if diff > 0 else 'extra'}). Count again together, or accept it when closing.",
         "/owner/series?tab=exams", Notification.Level.URGENT)
    return Response({"matched": False, "detail": "Your count doesn't match the records. The manager has been told. "
                                                 "Count again carefully; if it still differs, the manager will decide."})
