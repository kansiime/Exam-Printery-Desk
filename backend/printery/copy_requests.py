"""Requests for more copies.

A sales person (who hears from schools) or a store keeper (who sees stock running low) asks for more copies of an
exam: which class, how many, and which schools want them. The branch manager is alerted (and the super admin gets a
copy, as for every alert). The manager sees how that class stands (ordered, printed, in the store, with sales people,
sold) and either approves it, for the number asked or a different number, which places the extra print order and
alerts the printer, or turns it down with a reason. The person who asked is told either way, and every request and
decision is kept.

A request names one exam; for a term exam it means that class of that round (an approval adds an extra order to
the round). The store keeper and sales people still never see how many were ordered or printed.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from accounts.models import User

from .branching import use_branch
from .models import CopyRequest, Exam, Notification
from .notify import OWNER, PRINTER, SALES, STORE, tell, tell_roles
from .permissions import is_boss, role_of
from .services import Ledger

ACTION = Notification.Level.ACTION
MAX_COPIES = 20000


def class_name(exam):
    """The class or exam a request is for, without the order number."""
    if exam.series_id:
        from .series import LABEL
        return f"{exam.series.title} · {LABEL.get(exam.level, exam.level)}"
    return exam.name


def same_class(exam):
    """Every print order of the same class of the same round (or just this exam)."""
    if exam.series_id:
        return list(Exam.objects.filter(series_id=exam.series_id, level=exam.level))
    return [exam]


def standing(exam, L):
    """How the class stands, for the manager deciding."""
    rows = [L.exam_stats(e) for e in same_class(exam) if e.id in L.exams]
    total = lambda k: sum(r[k] or 0 for r in rows)  # noqa: E731
    return {"ordered": sum(e.ordered_qty for e in same_class(exam)), "printed": total("printed"), "in_store": total("in_store"),
            "with_sales": total("with_sales"), "sold": total("sold"), "orders": len(rows)}


class RequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = CopyRequest
        fields = ["id", "exam", "qty", "schools", "note"]

    def validate_qty(self, qty):
        if not 1 <= qty <= MAX_COPIES:
            raise serializers.ValidationError(f"Ask for between 1 and {MAX_COPIES:,} copies.")
        return qty

    def validate_exam(self, exam):
        user = self.context["request"].user
        if exam.cancelled_at or exam.branch_id != user.branch_id:
            raise serializers.ValidationError("Choose an exam of your branch.")
        if exam.closed_at or (exam.series_id and exam.series.closed_at):
            raise serializers.ValidationError(f"{class_name(exam)} is closed. Ask your manager to reopen it first.")
        if exam.series_id and exam.series.closing_started_at:
            raise serializers.ValidationError(f"{exam.series.title} is closing. No more copies can be ordered for it.")
        return exam


class Allowed(BasePermission):
    """Sales people and store keepers ask; the manager and the super admin decide (in any branch: the request says which)."""

    def has_permission(self, request, view):
        r = role_of(request)
        if view.action == "create" or view.action == "withdraw":
            return r in (SALES, STORE)
        if view.action in ("approve", "decline"):
            return is_boss(request)
        return r is not None


class CopyRequestViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = RequestSerializer
    permission_classes = [Allowed]
    branch_free = True

    def get_queryset(self):
        qs = CopyRequest.objects.select_related("exam", "exam__series", "created_by", "decided_by", "order")
        return qs if is_boss(self.request) else qs.filter(created_by=self.request.user)

    def row(self, r, L=None):
        data = {"id": r.id, "exam": r.exam_id, "class_name": class_name(r.exam), "qty": r.qty, "schools": r.schools, "note": r.note,
                "status": r.status, "status_label": r.get_status_display(), "by": r.created_by.display_name if r.created_by else "",
                "by_role": r.created_by.get_role_display() if r.created_by else "", "created_at": r.created_at,
                "approved_qty": r.approved_qty, "decided_by": r.decided_by.display_name if r.decided_by else "",
                "decided_at": r.decided_at, "decision_note": r.decision_note}
        if L is not None:  # only the manager sees the numbers
            data["standing"] = standing(r.exam, L)
            data["order"] = r.order.name if r.order else ""
        return data

    def list(self, request, *args, **kwargs):
        rows = list(self.get_queryset()[:200])
        L = Ledger() if is_boss(request) else None
        return Response([self.row(r, L) for r in rows])

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        r = ser.save(created_by=request.user)
        who = f"{request.user.display_name} ({request.user.get_role_display().lower()})"
        tell_roles([OWNER], f"{who} asks for {r.qty:,} more copies of {class_name(r.exam)}",
                   "; ".join(x for x in (f"For: {r.schools}" if r.schools else "", r.note) if x) or "Approve or turn it down on Overview.",
                   "/owner#requests", ACTION)
        return Response(self.row(r), status=201)

    def pending(self, pk):
        r = self.get_queryset().filter(pk=pk).first()
        if not r:
            return None, Response({"detail": "Not found."}, status=404)
        if r.status != CopyRequest.Status.PENDING:
            return None, Response({"detail": f"This request is already {r.get_status_display().lower()}."}, status=400)
        return r, None

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def approve(self, request, pk=None):
        """{qty (optional: the number to print, if not what was asked), note (optional)}: places the extra print order."""
        r, err = self.pending(pk)
        if err:
            return err
        try:
            qty = int(request.data.get("qty") or r.qty)
        except (TypeError, ValueError):
            return Response({"qty": "Enter a number of copies."}, status=400)
        if not 1 <= qty <= MAX_COPIES:
            return Response({"qty": f"Order between 1 and {MAX_COPIES:,} copies."}, status=400)
        note = str(request.data.get("note") or "").strip()[:300]
        exam = r.exam
        if exam.closed_at or (exam.series_id and (exam.series.closed_at or exam.series.closing_started_at)):
            return Response({"detail": f"{class_name(exam)} is closed or closing, so no more copies can be ordered."}, status=400)
        why = f"Asked for by {r.created_by.display_name}" + (f" for {r.schools}" if r.schools else "") + (f". {note}" if note else "")
        with use_branch(r.branch_id):  # the order belongs to the request's branch, whichever branch the super admin is looking at
            if exam.series_id:
                from .series import place_order
                _, made = place_order(exam.series, {"lines": [{"level": exam.level, "qty": qty, "pages": exam.pages}],
                                                    "sides": exam.sides, "numbered": exam.numbered, "note": why[:300]}, request.user)
                order = made[0]
            else:
                n = Exam.all_objects.filter(name__startswith=exam.name.split(" (more copies")[0]).count()
                order = Exam.objects.create(name=f"{exam.name.split(' (more copies')[0]} (more copies {n})", ordered_qty=qty,
                                            price=exam.price, pages=exam.pages, sides=exam.sides, numbered=exam.numbered,
                                            exam_date=exam.exam_date, note=why[:300], created_by=request.user)
                tell_roles([PRINTER], f"New print order: {order.name}", f"Print {qty:,} copies ({order.pages} pages each). {why}",
                           "/print", ACTION)
            r.status, r.approved_qty, r.decided_by, r.decided_at = CopyRequest.Status.APPROVED, qty, request.user, timezone.now()
            r.decision_note, r.order = note, order
            r.save()
            told = f"{request.user.display_name} approved {qty:,} copies" + (f" (you asked for {r.qty:,})" if qty != r.qty else "")
            tell([r.created_by], f"Your request for more {class_name(exam)} was approved", f"{told}. They have gone to printing."
                 + (f" {note}" if note else ""), "/field" if r.created_by.role == User.Role.SALES else "/store")
        return Response(self.row(r, Ledger()))

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def decline(self, request, pk=None):
        """{note: the reason, required}"""
        r, err = self.pending(pk)
        if err:
            return err
        note = str(request.data.get("note") or "").strip()
        if len(note) < 3:
            return Response({"note": "Say why, so they know what to tell the schools."}, status=400)
        with use_branch(r.branch_id):
            r.status, r.decided_by, r.decided_at, r.decision_note = CopyRequest.Status.DECLINED, request.user, timezone.now(), note[:300]
            r.save()
            tell([r.created_by], f"Your request for more {class_name(r.exam)} was turned down", f"{request.user.display_name}: {note}",
                 "/field" if r.created_by.role == User.Role.SALES else "/store")
        return Response(self.row(r, Ledger()))

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        r, err = self.pending(pk)
        if err:
            return err
        r.status = CopyRequest.Status.WITHDRAWN
        r.save(update_fields=["status"])
        return Response(self.row(r))

