import hmac
import re

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from accounts.models import User

from . import serializers as S
from .models import (
    CANCELLABLE, CashHandover, CorrectionRequest, Exam, ExamSeries, Issue, Method, MomoLine, OtherPrint, OwnerHandover,
    PaperIssue, Payment, PrintRun, Return, School, SchoolCheck, StockCount, StockCountItem, StoreCountTry, StoreReceipt, Visit,
)
from .branching import ALL, filter_scope, scope, use_branch
from .permissions import OWNER, PRINTER, SALES, STORE, is_boss, role_of, roles
from .services import Ledger, audit, weekly_schools
from .tasks import send_visit_confirmation
from . import notify as N
from .models import Notification


# ---------- health and photos ----------
@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    from django.db import connection
    connection.ensure_connection()
    return Response({"ok": True})


def protected_media(request, path):
    from django.http import HttpResponseForbidden
    from django.views.static import serve
    if not request.user.is_authenticated:
        return HttpResponseForbidden("Sign in to see photos.")
    from django.http import Http404, HttpResponse
    from .models import StoredFile
    row = StoredFile.objects.filter(name=path).first()
    if row is not None:
        resp = HttpResponse(bytes(row.content), content_type=row.content_type)
        resp["Cache-Control"] = "private, max-age=86400"
        return resp
    try:  # photos saved on the disk before they moved to the database
        return serve(request, path, document_root=settings.MEDIA_ROOT)
    except Http404:
        raise Http404("This photo is no longer stored. Photos saved before the move to the database were lost when the server restarted.")


# ---------- auth ----------
class LoginThrottle(ScopedRateThrottle):
    scope = "login"


def me_payload(user):
    from accounts.models import Branch
    branch = user.branch if user.branch_id else None
    return {"id": user.id, "username": user.username, "name": user.display_name,
            "first_name": user.first_name, "last_name": user.last_name, "phone": user.phone,
            "role": OWNER if user.is_superuser else user.role, "business": settings.BUSINESS_NAME,
            "branch": {"id": branch.id, "name": branch.name} if branch else None,
            # The super admin chooses which branch to work in; everyone else works in their own.
            "branches": [{"id": b.id, "name": b.name, "is_active": b.is_active} for b in Branch.objects.all()] if user.is_admin else []}


def record_sign_in(request, username, user, success):
    from accounts.models import SignIn
    SignIn.objects.create(user=user, username=username[:150], success=success,
                          ip=request.META.get("REMOTE_ADDR") or None, device=request.headers.get("User-Agent", "")[:200])


@api_view(["GET"])
@permission_classes([AllowAny])
@ensure_csrf_cookie
def csrf(request):
    return Response({"ok": True})


MAX_WRONG_PASSWORDS = 5
LOCK_MINUTES = 15


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LoginThrottle])
def login_view(request):
    """Sign in. After 5 wrong passwords in a row the account is locked for 15 minutes (the owner can unlock it)."""
    username = str(request.data.get("username", "")).strip()
    account = User.objects.filter(username__iexact=username).first()
    now = timezone.now()
    if account and account.locked_until and account.locked_until > now:
        mins = max(1, int((account.locked_until - now).total_seconds() // 60) + 1)
        return Response({"detail": f"This account is locked after too many wrong passwords. Try again in {mins} minutes, or ask the owner to unlock it."}, status=400)
    user = authenticate(request, username=account.username if account else username, password=request.data.get("password", ""))
    closed_branch = user and user.branch_id and not user.branch.is_active and not user.is_admin
    record_sign_in(request, username, account, bool(user) and not closed_branch)
    if closed_branch:
        return Response({"detail": f"The {user.branch.name} branch is closed, so its accounts can't sign in. Ask the super admin."}, status=400)
    if not user:
        if account:
            account.failed_logins += 1
            fields = ["failed_logins"]
            if account.failed_logins >= MAX_WRONG_PASSWORDS:
                account.locked_until, account.failed_logins = now + timezone.timedelta(minutes=LOCK_MINUTES), 0
                fields.append("locked_until")
                with use_branch(account.branch_id if account.branch_id else ALL):
                    N.tell_roles([OWNER], f"{account.display_name}'s account was locked",
                                 f"{MAX_WRONG_PASSWORDS} wrong passwords in a row. It unlocks by itself in {LOCK_MINUTES} minutes, or unlock it on Team. "
                                 "If it wasn't them, someone may be guessing the password.", "/owner/team", Notification.Level.URGENT, exclude=account)
            account.save(update_fields=fields)
            left = MAX_WRONG_PASSWORDS - account.failed_logins
            if account.locked_until and account.locked_until > now:
                return Response({"detail": f"Too many wrong passwords. The account is locked for {LOCK_MINUTES} minutes."}, status=400)
            if left <= 2:
                return Response({"detail": f"Wrong username or password. {left} tr{'y' if left == 1 else 'ies'} left before the account locks."}, status=400)
        return Response({"detail": "Wrong username or password."}, status=400)
    if user.failed_logins or user.locked_until:
        user.failed_logins, user.locked_until = 0, None
        user.save(update_fields=["failed_logins", "locked_until"])
    login(request, user)
    from accounts.sessions import start
    start(request, user)
    return Response(me_payload(user))


@api_view(["POST"])
def logout_view(request):
    from accounts.models import UserSession
    from accounts.sessions import end
    if request.session.session_key:
        end([request.session.session_key], UserSession.End.SIGNED_OUT, by=request.user if request.user.is_authenticated else None)
    logout(request)
    return Response({"ok": True})


@api_view(["GET", "PATCH"])
def me(request):
    """GET: who is signed in. PATCH: change your own name and phone (not your role)."""
    user = request.user
    if request.method == "PATCH":
        first = str(request.data.get("first_name", user.first_name)).strip()[:150]
        if not first:
            return Response({"first_name": "Enter your first name."}, status=400)
        user.first_name = first
        user.last_name = str(request.data.get("last_name", user.last_name)).strip()[:150]
        user.phone = str(request.data.get("phone", user.phone)).strip()[:20]
        user.save(update_fields=["first_name", "last_name", "phone"])
    return Response(me_payload(user))


# ---------- base ----------
class BranchScoped:
    """A class-level `queryset` is built once, before anyone signs in, so it can't know the branch:
    filter it by the branch in force on every request."""

    def get_queryset(self):
        qs = super().get_queryset()
        if any(f.name == "branch" for f in qs.model._meta.fields):
            return filter_scope(qs, shared_when_none=getattr(qs.model, "SHARED_WHEN_NO_BRANCH", False))
        return qs


class CreateListViewSet(BranchScoped, mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Business records are created and read, never edited or deleted. The owner cancels them."""

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class UserViewSet(viewsets.ModelViewSet):
    """The super admin manages everyone (in the chosen branch, or all); a branch manager, their branch's workers."""

    serializer_class = S.UserSerializer
    permission_classes = [roles(OWNER)]
    http_method_names = ["get", "post", "patch"]
    branch_free = True  # the super admin can add a manager while looking at all branches

    def get_queryset(self):
        live = Q(sessions__ended_at__isnull=True)
        qs = User.objects.select_related("branch").annotate(last_active=Max("sessions__last_seen", filter=live),
                                                            devices=Count("sessions", filter=live)).order_by("branch__name", "role", "first_name")
        me = self.request.user
        if not me.is_admin:
            return qs.filter(branch_id=me.branch_id).exclude(role=OWNER).exclude(is_superuser=True)
        s = scope()
        if s == ALL:
            return qs
        return qs.filter(Q(branch_id=s) | Q(role=OWNER) | Q(is_superuser=True)) if s is not None else qs.filter(branch__isnull=True)

    @action(detail=True, methods=["get", "post"])
    def sessions(self, request, pk=None):
        """GET: the person's signed-in devices. POST: sign them out everywhere."""
        from accounts.models import UserSession
        from accounts.sessions import end_all, rows
        u = self.get_object()
        if request.method == "POST":
            end_all(u, UserSession.End.REVOKED, by=request.user)
            return Response({"ok": True})
        return Response(rows(u))

    @action(detail=True, methods=["post"])
    def unlock(self, request, pk=None):
        u = self.get_object()
        u.failed_logins, u.locked_until = 0, None
        u.save(update_fields=["failed_logins", "locked_until"])
        return Response({"ok": True})


class ExamViewSet(CreateListViewSet, mixins.UpdateModelMixin):
    serializer_class = S.ExamSerializer
    permission_classes = [roles(OWNER, read=(PRINTER, STORE, SALES))]
    queryset = Exam.objects.all()
    http_method_names = ["get", "post", "patch"]

    def perform_create(self, serializer):
        e = serializer.save(created_by=self.request.user)
        N.tell_roles([PRINTER], f"New print order: {e.name}", f"Print {e.ordered_qty:,} copies. {e.note}".strip(),
                     "/print", Notification.Level.ACTION)


class PrintViewSet(CreateListViewSet):
    permission_classes = [roles(OWNER, PRINTER)]
    queryset = PrintRun.objects.select_related("exam", "created_by")

    def get_serializer_class(self):
        return S.PrintStartSerializer if self.action == "create" else S.PrintRunSerializer

    def perform_create(self, serializer):
        run = serializer.save(created_by=self.request.user)
        N.tell_roles([OWNER], f"{self.request.user.display_name} started printing {run.exam.name}",
                     (f"Meter before: {run.meter_before:,} on {run.machine}." if run.meter_before is not None else "No meter reading was entered."), "/owner/fraud", photos=[N.photo_url(run.photo_before)],
                     exclude=self.request.user)

    @action(detail=True, methods=["post"])
    def finish(self, request, pk=None):
        run = self.get_object()
        # With several printers, only the person who started a job (or the owner) may post it.
        if run.created_by_id and run.created_by_id != request.user.id and not is_boss(request):
            return Response({"detail": f"{run.created_by.display_name} started this job, so they must post it. Ask the manager if they can't."}, status=403)
        ser = S.PrintFinishSerializer(run, data=request.data)
        ser.is_valid(raise_exception=True)
        ser.save(done_at=timezone.now())
        e = run.exam
        from .services import meter_check
        m = meter_check(e, run)
        N.tell_roles([OWNER], f"{request.user.display_name} printed {run.qty:,} copies of {e.name}",
                     (f"Meter {run.meter_before:,} → {run.meter_after:,} = {run.meter_pages:,} pages, "
                      f"{m['per_copy']} pages per copy with {run.spoilt} spoilt. " + (m["problem"][:1].upper() + m["problem"][1:] if m["problem"] else "Meter matches.")
                      if run.meter_pages is not None else f"{run.spoilt} spoilt. No meter readings were entered."),
                     "/owner/fraud", Notification.Level.URGENT if m["level"] == "bad" else Notification.Level.INFO,
                     photos=[N.photo_url(run.photo_before), N.photo_url(run.photo_after)], exclude=request.user)
        N.tell_roles([STORE], f"{e.name} is printed", "Fold and count the copies, then confirm the count.", "/store", Notification.Level.ACTION)
        N.check_findings()
        return Response(S.PrintRunSerializer(run, context={"request": request}).data)


class OtherPrintViewSet(CreateListViewSet):
    serializer_class = S.OtherPrintSerializer
    permission_classes = [roles(OWNER, PRINTER)]
    queryset = OtherPrint.objects.all()

    def perform_create(self, serializer):
        o = serializer.save(created_by=self.request.user)
        N.tell_roles([OWNER], f"{self.request.user.display_name} recorded other printing", f"{o.description}: meter {o.meter_before:,} → {o.meter_after:,}.",
                     "/print", photos=[N.photo_url(o.photo_before), N.photo_url(o.photo_after)], exclude=self.request.user)
        N.check_findings()


class ReceiptViewSet(CreateListViewSet):
    serializer_class = S.ReceiptSerializer
    permission_classes = [roles(OWNER, STORE)]
    queryset = StoreReceipt.objects.select_related("exam")

    TRIES = 2  # a count that differs from the printer's is not saved the first time: the store counts again

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get("disputed"):
            qs = qs.filter(disputed=True)
        return qs

    def create(self, request, *args, **kwargs):
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        exam, qty, name = ser.validated_data["exam"], ser.validated_data["qty"], request.user.display_name
        printed = PrintRun.objects.filter(exam=exam, done_at__isnull=False).order_by("-done_at").first()
        if printed and printed.qty is not None and printed.qty != qty:
            tries = StoreCountTry.objects.filter(exam=exam).count() + 1
            if tries < self.TRIES:
                StoreCountTry.objects.create(exam=exam, qty=qty, created_by=request.user, branch=exam.branch)
                N.tell_roles([OWNER], f"{name}'s count of {exam.name} doesn't match the printer's",
                             f"Printer posted {printed.qty:,}; the store counted {qty:,}. The store keeper is counting again.",
                             "/owner", Notification.Level.INFO, exclude=request.user)
                # No number given back: the count stays blind.
                return Response({"qty": "Your count doesn't match. Nothing was saved. Fold and count all the copies again carefully, "
                                        "then enter the new count.", "matched": False, "tries": tries}, status=400)
            r = ser.save(created_by=request.user, disputed=True, printed_qty=printed.qty)
            N.tell_roles([OWNER], f"Count disputed: {exam.name}",
                         f"The printer posted {printed.qty:,}; {name} counted {qty:,} twice. Nothing can be issued until you decide "
                         "the right number on the Overview.", "/owner", Notification.Level.URGENT, exclude=request.user)
            N.check_findings()
            data = self.get_serializer(r).data
            return Response({**data, "matched": False}, status=201)
        r = ser.save(created_by=request.user)
        N.tell_roles([OWNER], f"{name} counted {r.qty:,} copies of {exam.name}", "Counts match." if printed else "",
                     "/owner", Notification.Level.INFO, exclude=request.user)
        N.check_findings()
        return Response({**self.get_serializer(r).data, "matched": True}, status=201)

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        """The owner or manager decides the right number for a disputed count."""
        if not is_boss(request):
            return Response({"detail": "Only the owner or a manager can decide a disputed count."}, status=403)
        r = self.get_object()
        if not r.disputed:
            return Response({"detail": "This count is not disputed."}, status=400)
        try:
            qty = int(request.data.get("qty"))
            assert qty >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"qty": "Enter the right number of copies."}, status=400)
        note = str(request.data.get("note") or "").strip()[:200]
        if qty != r.qty and sum((r.classes or {}).values()) != qty:
            r.classes = {}
        whose = "store's count" if qty == r.qty else "printer's count" if qty == r.printed_qty else "a recount"
        r.qty, r.disputed, r.resolved_at, r.resolved_by = qty, False, timezone.now(), request.user
        r.resolution = f"{request.user.display_name} decided {qty:,} ({whose})" + (f": {note}" if note else "")
        r.save()
        StoreCountTry.objects.filter(exam=r.exam).delete()
        if r.created_by:
            N.tell([r.created_by], f"{r.exam.name}: the count is decided",
                   f"{request.user.display_name} set it to {qty:,} copies. You can issue copies of this exam now.", "/store")
        N.check_findings()
        return Response(self.get_serializer(r).data)


class IssueViewSet(CreateListViewSet):
    """Copies given to a sales person. The store keeper, the owner or a manager issues them; the sales person collects
    them at the store and enters their own count (blind). A match accepts them; a mismatch is counted again together
    at the store; if it still differs, the owner or a manager decides."""
    serializer_class = S.IssueSerializer
    permission_classes = [roles(OWNER, STORE, read=(SALES,)) ]
    TRIES = 2

    def get_queryset(self):
        qs = Issue.objects.select_related("exam", "sales", "created_by", "handed_by")
        if role_of(self.request) == SALES:
            qs = qs.filter(sales=self.request.user)
        if self.request.query_params.get("disputed"):
            qs = qs.filter(disputed=True)
        return qs

    def get_permissions(self):
        if self.action == "accept":
            return [roles(SALES)()]
        if self.action == "handover":
            return [roles(STORE)()]
        return super().get_permissions()

    def perform_create(self, serializer):
        store = role_of(self.request) == STORE
        # The store keeper hands copies over as they issue them; copies given by a boss wait for "Handed over".
        x = serializer.save(created_by=self.request.user, **({"handed_at": timezone.now(), "handed_by": self.request.user} if store else {}))
        by = self.request.user.display_name
        if store:
            # No number: the sales person counts the copies themselves (blind count).
            N.tell([x.sales], f"{by} gave you copies of {x.exam.name}",
                   "Count them yourself and enter how many you received.", "/field/copies", Notification.Level.ACTION)
        else:
            # The owner or a manager distributed them: the copies are in the store, so the sales person collects
            # them there and counts them in front of the store keeper.
            N.tell([x.sales], f"{by} gave you copies of {x.exam.name}",
                   "Collect them from the store. Once the store keeper hands them over, count them there yourself and "
                   "enter how many you received.", "/field/copies", Notification.Level.ACTION)
            N.tell_roles([STORE], f"Hand over {x.exam.name} to {x.sales.display_name}",
                         f"{by} gave {x.sales.display_name} {x.qty:,} copies. When they come, hand them over and tap "
                         "\"Handed over\"; they then count them in front of you.", "/store/issue", Notification.Level.ACTION)
        N.check_findings()

    @action(detail=False, methods=["post"])
    def bulk(self, request):
        """Several classes at once from the stock table: {sales, rows: [{exam, qty, serials?}]}. All or nothing."""
        rows = [r for r in (request.data.get("rows") or []) if r and int(r.get("qty") or 0) > 0]
        if not rows:
            return Response({"detail": "Type the number of copies for at least one class."}, status=400)
        errors, made = {}, []
        with transaction.atomic():
            for r in rows:
                ser = self.get_serializer(data={"exam": r.get("exam"), "sales": request.data.get("sales"), "qty": r.get("qty"),
                                                "serials": r.get("serials") or "", "classes": {}})
                if not ser.is_valid():
                    errors[str(r.get("exam"))] = ser.errors
                    continue
                self.perform_create(ser)
                made.append(ser.data)
            if errors:
                transaction.set_rollback(True)
                first = next(iter(errors.values()))
                msg = first.get("non_field_errors", first.get("serials", first.get("qty", ["Check this class."])))
                return Response({"detail": str(msg[0] if isinstance(msg, list) else msg), "rows": errors}, status=400)
        return Response(made, status=201)

    def _keepers(self, issue):
        """Who handed the copies over: the store keeper who issued them, or every store keeper when a boss did."""
        if issue.handed_by and issue.handed_by.role == User.Role.STORE:
            return [issue.handed_by] + ([issue.created_by] if issue.created_by and issue.created_by != issue.handed_by else [])
        if issue.created_by and issue.created_by.role == User.Role.STORE:
            return [issue.created_by]
        return N.people(STORE) + ([issue.created_by] if issue.created_by else [])

    @action(detail=True, methods=["post"])
    def handover(self, request, pk=None):
        """The store keeper confirms they physically handed the copies to the sales person."""
        issue = self.get_object()
        if not issue.handed_at:
            issue.handed_at, issue.handed_by = timezone.now(), request.user
            issue.save(update_fields=["handed_at", "handed_by"])
            N.tell([issue.sales], f"{request.user.display_name} handed you copies of {issue.exam.name}",
                   "Count them now and enter how many you received.", "/field/copies", Notification.Level.ACTION)
            if issue.created_by and issue.created_by != request.user:
                N.tell([issue.created_by], f"{issue.exam.name} handed over to {issue.sales.display_name}",
                       f"{request.user.display_name} handed over the copies. {issue.sales.display_name} is counting them.", "/store/issue")
        return Response(S.IssueSerializer(issue, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        """The sales person enters the copies they counted. A match accepts them; a mismatch is counted again
        together; still different, the owner or a manager decides."""
        issue = self.get_object()
        if issue.accepted_at or issue.disputed:
            return Response(S.IssueSerializer(issue, context={"request": request}).data)
        if not issue.handed_at:
            return Response({"counted": "The store keeper hasn't handed these copies over yet. Collect them at the store; "
                                        "you can count once the store keeper taps \"Handed over\"."}, status=400)
        try:
            counted = int(request.data.get("counted"))
            assert counted >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"counted": "Count the copies and enter how many you received."}, status=400)
        issue.sales_count, issue.count_tries = counted, issue.count_tries + 1
        name, exam, keepers = request.user.display_name, issue.exam.name, self._keepers(issue)
        if counted == issue.qty:
            issue.accepted_at = timezone.now()
            issue.save(update_fields=["sales_count", "count_tries", "accepted_at"])
            N.tell(keepers, f"{name} counted and accepted {issue.qty:,} copies of {exam}", "Counts match.", "/store/issue")
            return Response(S.IssueSerializer(issue, context={"request": request}).data)
        if issue.count_tries < self.TRIES:
            issue.save(update_fields=["sales_count", "count_tries"])
            N.tell(keepers + N.people(OWNER), f"{name}'s count doesn't match: {exam}",
                   f"{issue.qty:,} copies were issued; {name} counted {counted:,}. Count the copies again together at the store.",
                   "/store/issue", Notification.Level.ACTION)
            return Response({"counted": "Your count doesn't match what was issued. Nothing was accepted. Count the copies "
                                        "again together with the store keeper, then enter the new count.", "matched": False}, status=400)
        issue.disputed = True
        issue.save(update_fields=["sales_count", "count_tries", "disputed"])
        N.tell(keepers + N.people(OWNER, level=Notification.Level.URGENT), f"Issue disputed: {exam}",
               f"{issue.qty:,} copies were issued; {name} counted {counted:,} after counting again. The owner or a manager "
               "must decide the right number on the Overview.", "/owner", Notification.Level.URGENT)
        N.check_findings()
        return Response({**S.IssueSerializer(issue, context={"request": request}).data, "matched": False})

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        if not is_boss(request):
            return Response({"detail": "Only the owner or a manager can decide a disputed issue."}, status=403)
        x = self.get_object()
        if not x.disputed:
            return Response({"detail": "This issue is not disputed."}, status=400)
        try:
            qty = int(request.data.get("qty"))
            assert qty >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"qty": "Enter the right number of copies."}, status=400)
        most = Ledger().exam_stats(x.exam)["in_store"] + x.qty
        if qty > most:
            return Response({"qty": f"The store has only {most:,} copies of this exam."}, status=400)
        note = str(request.data.get("note") or "").strip()[:200]
        whose = "issued number" if qty == x.qty else "sales person's count" if qty == x.sales_count else "a recount"
        if qty != x.qty and sum((x.classes or {}).values()) != qty:
            x.classes = {}
        x.qty, x.disputed, x.accepted_at, x.resolved_at, x.resolved_by = qty, False, timezone.now(), timezone.now(), request.user
        x.resolution = f"{request.user.display_name} decided {qty:,} ({whose})" + (f": {note}" if note else "")
        x.save()
        N.tell([u for u in [x.created_by, x.sales] if u and u != request.user], f"Copies of {x.exam.name} for {x.sales.display_name} decided",
               f"{request.user.display_name} set it to {qty:,} copies.", "/store/issue")
        N.check_findings()
        return Response(S.IssueSerializer(x, context={"request": request}).data)


class ReturnViewSet(CreateListViewSet):
    """Copies a sales person brings back. The store keeper counts them; the sales person enters their own count
    (blind). A match accepts the return; a mismatch is counted again together; if it still differs, the owner or a
    manager decides. Until then the copies are neither the sales person's to sell nor the store's to issue."""
    serializer_class = S.ReturnSerializer
    permission_classes = [roles(OWNER, STORE, read=(SALES,))]
    TRIES = 2

    def get_queryset(self):
        qs = Return.objects.select_related("exam", "sales", "created_by")
        if role_of(self.request) == SALES:
            qs = qs.filter(sales=self.request.user)
        if self.request.query_params.get("disputed"):
            qs = qs.filter(disputed=True)
        return qs

    def get_permissions(self):
        if self.action in ("confirm", "hand_back"):
            return [roles(SALES)()]
        if self.action == "count":
            return [roles(STORE)()]
        return super().get_permissions()

    def perform_create(self, serializer):
        now = timezone.now()
        x = serializer.save(created_by=self.request.user, handed_at=now, counted_at=now, counted_by=self.request.user)
        # No number: the sales person counts what they handed back themselves.
        N.tell([x.sales], f"{self.request.user.display_name} took back copies of {x.exam.name} from you",
               "Enter how many copies you handed back. Count them yourself.", "/field/copies", Notification.Level.ACTION)
        N.check_findings()

    @action(detail=False, methods=["post"])
    def bulk(self, request):
        """Several classes at once from the stock table: {sales, rows: [{exam, qty, serials?}]}. All or nothing."""
        rows = [r for r in (request.data.get("rows") or []) if r and int(r.get("qty") or 0) > 0]
        if not rows:
            return Response({"detail": "Type the number of copies for at least one class."}, status=400)
        errors, made = {}, []
        with transaction.atomic():
            for r in rows:
                ser = self.get_serializer(data={"exam": r.get("exam"), "sales": request.data.get("sales"), "qty": r.get("qty"),
                                                "serials": r.get("serials") or "", "classes": {}})
                if not ser.is_valid():
                    errors[str(r.get("exam"))] = ser.errors
                    continue
                self.perform_create(ser)
                made.append(ser.data)
            if errors:
                transaction.set_rollback(True)
                first = next(iter(errors.values()))
                msg = first.get("non_field_errors", first.get("serials", first.get("qty", ["Check this class."])))
                return Response({"detail": str(msg[0] if isinstance(msg, list) else msg), "rows": errors}, status=400)
        return Response(made, status=201)

    @action(detail=False, methods=["post"], url_path="hand-back")
    def hand_back(self, request):
        """The sales person hands copies back at the store and taps "Handed over" with their own count, for one class
        ({exam, counted}) or several from their table ({rows: [{exam, counted}]}, all or nothing). The store keeper
        then counts them blind."""
        rows = request.data.get("rows")
        if rows is None:
            rows = [{"exam": request.data.get("exam"), "counted": request.data.get("counted")}]
        try:
            rows = [{"exam": int(r.get("exam")), "counted": int(r.get("counted") or 0)} for r in rows if r]
        except (TypeError, ValueError):
            return Response({"counted": "Count the copies you are handing back and enter the number."}, status=400)
        rows = [r for r in rows if r["counted"] > 0]
        if not rows:
            return Response({"counted": "Count the copies you are handing back and enter the number."}, status=400)
        exams = {e.id: e for e in Exam.objects.filter(pk__in=[r["exam"] for r in rows])}
        holding = Ledger().sales_stats(request.user.id)["per_exam"]
        for r in rows:
            e = exams.get(r["exam"])
            if not e:
                return Response({"exam": "Choose the exam."}, status=400)
            if e.closed_at:
                return Response({"exam": f"{e.name} is closed."}, status=400)
            if r["counted"] > holding.get(e.id, 0):
                return Response({"counted": f"{e.name}: you hold only {holding.get(e.id, 0):,} copies."}, status=400)
        made = []
        with transaction.atomic():
            for r in rows:
                made.append(Return.objects.create(exam=exams[r["exam"]], sales=request.user, qty=r["counted"], sales_count=r["counted"],
                                                  handed_at=timezone.now(), created_by=request.user))
        names = ", ".join(x.exam.name for x in made)
        N.tell_roles([STORE], f"{request.user.display_name} handed back copies",
                     f"{names}. Count them yourself and enter how many you received.", "/store/returns", Notification.Level.ACTION)
        N.check_findings()
        data = S.ReturnSerializer(made, many=True, context={"request": request}).data
        return Response(data if request.data.get("rows") is not None else data[0], status=201)

    @action(detail=True, methods=["post"])
    def count(self, request, pk=None):
        """The store keeper counts copies a sales person handed back (blind). A match accepts the return; a mismatch
        is counted again together; still different, the owner or a manager decides."""
        x = self.get_object()
        if x.counted_at or x.accepted_at or x.disputed:
            return Response(S.ReturnSerializer(x, context={"request": request}).data)
        try:
            qty = int(request.data.get("qty"))
            assert qty >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"qty": "Count the copies and enter how many you received."}, status=400)
        try:
            classes = S.clean_classes(request.data.get("classes"), qty, x.exam)
            serials = str(request.data.get("serials") or "")
            S.check_serials(x.exam, serials, qty)
        except serializers.ValidationError as e:
            return Response(e.detail, status=400)
        x.count_tries += 1
        x.counted_by = request.user
        name, exam, sales = request.user.display_name, x.exam.name, x.sales.display_name
        if qty == x.sales_count:
            x.qty, x.classes, x.serials, x.counted_at, x.accepted_at = qty, classes, serials, timezone.now(), timezone.now()
            x.save()
            N.tell([x.sales], f"{name} confirmed the return of {exam}", f"Counts match: {qty:,} copies are back in the store.", "/field/copies")
            return Response(S.ReturnSerializer(x, context={"request": request}).data)
        if x.count_tries < self.TRIES:
            x.store_try = qty
            x.save(update_fields=["count_tries", "counted_by", "store_try"])
            N.tell([x.sales] + N.people(OWNER), f"Return counts don't match: {exam}",
                   f"{sales} handed back {x.sales_count:,}; the store counted {qty:,}. Count the copies again together.", "/field/copies",
                   Notification.Level.ACTION)
            return Response({"qty": "Your count doesn't match the sales person's. Nothing was saved. Count the copies again "
                                    "together with them, then enter the new count.", "matched": False}, status=400)
        x.qty, x.classes, x.serials, x.counted_at, x.disputed = qty, classes, serials, timezone.now(), True
        x.save()
        N.tell([x.sales] + N.people(OWNER, level=Notification.Level.URGENT), f"Return disputed: {exam}",
               f"The store counted {qty:,}; {sales} counted {x.sales_count:,} after counting again. The owner or a manager must "
               "decide the right number on the Overview.", "/owner", Notification.Level.URGENT)
        N.check_findings()
        return Response({**S.ReturnSerializer(x, context={"request": request}).data, "matched": False})

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        x = self.get_object()
        if x.accepted_at or x.disputed:
            return Response(S.ReturnSerializer(x, context={"request": request}).data)
        if not x.counted_at:
            return Response({"counted": "The store keeper hasn't counted these copies yet."}, status=400)
        try:
            counted = int(request.data.get("counted"))
            assert counted >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"counted": "Enter how many copies you handed back."}, status=400)
        x.sales_count, x.count_tries = counted, x.count_tries + 1
        name, exam, keeper = request.user.display_name, x.exam.name, [x.created_by] if x.created_by else []
        if counted == x.qty:
            x.accepted_at = timezone.now()
            x.save(update_fields=["sales_count", "count_tries", "accepted_at"])
            N.tell(keeper, f"{name} confirmed the return of {exam}", f"Counts match: {x.qty:,} copies are back in the store.", "/store/returns")
            return Response(S.ReturnSerializer(x, context={"request": request}).data)
        if x.count_tries < self.TRIES:
            x.save(update_fields=["sales_count", "count_tries"])
            N.tell(keeper + N.people(OWNER), f"Return counts don't match: {exam}",
                   f"The store counted {x.qty:,}; {name} counted {counted:,}. Count the copies again together.", "/store/returns",
                   Notification.Level.ACTION)
            return Response({"counted": "Your count doesn't match the store keeper's. Nothing was saved. Count the copies "
                                        "again together with the store keeper, then enter the new count.", "matched": False}, status=400)
        x.disputed = True
        x.save(update_fields=["sales_count", "count_tries", "disputed"])
        N.tell(keeper + N.people(OWNER, level=Notification.Level.URGENT), f"Return disputed: {exam}",
               f"The store counted {x.qty:,}; {name} counted {counted:,} after counting again. The owner or a manager must "
               "decide the right number on the Overview.", "/owner", Notification.Level.URGENT)
        N.check_findings()
        return Response({**S.ReturnSerializer(x, context={"request": request}).data, "matched": False})

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        if not is_boss(request):
            return Response({"detail": "Only the owner or a manager can decide a disputed return."}, status=403)
        x = self.get_object()
        if not x.disputed:
            return Response({"detail": "This return is not disputed."}, status=400)
        try:
            qty = int(request.data.get("qty"))
            assert qty >= 0
        except (TypeError, ValueError, AssertionError):
            return Response({"qty": "Enter the right number of copies."}, status=400)
        most = Ledger().sales_stats(x.sales_id)["per_exam"].get(x.exam_id, 0) + x.qty
        if qty > most:
            return Response({"qty": f"{x.sales.display_name} had only {most:,} copies of this exam."}, status=400)
        note = str(request.data.get("note") or "").strip()[:200]
        whose = "store's count" if qty == x.qty else "sales person's count" if qty == x.sales_count else "a recount"
        if qty != x.qty and sum((x.classes or {}).values()) != qty:
            x.classes = {}
        x.qty, x.disputed, x.accepted_at, x.resolved_at, x.resolved_by = qty, False, timezone.now(), timezone.now(), request.user
        x.resolution = f"{request.user.display_name} decided {qty:,} ({whose})" + (f": {note}" if note else "")
        x.save()
        N.tell([u for u in [x.created_by, x.sales] if u], f"Return of {x.exam.name} decided",
               f"{request.user.display_name} set it to {qty:,} copies.", "/store/returns")
        N.check_findings()
        return Response(S.ReturnSerializer(x, context={"request": request}).data)


class SchoolViewSet(CreateListViewSet, mixins.UpdateModelMixin):
    serializer_class = S.SchoolSerializer
    permission_classes = [roles(OWNER, SALES, read=(STORE,))]
    queryset = School.objects.filter(merged_into__isnull=True)
    http_method_names = ["get", "post", "patch"]

    def get_permissions(self):
        if self.action in ("partial_update", "update", "merge"):
            return [roles(OWNER)()]
        return super().get_permissions()

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def merge(self, request, pk=None):
        school = self.get_object()
        target = School.objects.filter(pk=request.data.get("into"), merged_into__isnull=True).exclude(pk=school.pk).first()
        if not target:
            return Response({"detail": "Choose the school to merge into."}, status=400)
        Visit.all_objects.filter(school=school).update(school=target)
        SchoolCheck.all_objects.filter(school=school).update(school=target)
        school.merged_into = target
        school.save(update_fields=["merged_into"])
        return Response({"ok": True, "into": target.name})


class VisitViewSet(CreateListViewSet):
    serializer_class = S.VisitSerializer
    permission_classes = [roles(SALES, read=(OWNER,))]

    def get_queryset(self):
        qs = Visit.objects.select_related("exam", "school", "sales").prefetch_related("payments")
        return qs.filter(sales=self.request.user) if role_of(self.request) == SALES else qs

    def create(self, request, *args, **kwargs):
        # Offline phones retry with the same client_id; answer with the saved visit instead of a duplicate.
        client_id = request.data.get("client_id")

        def existing():
            v = Visit.all_objects.filter(client_id=client_id, sales=request.user).first() if client_id else None
            return Response(self.get_serializer(v).data, status=200) if v else None

        if (found := existing()) is not None:
            return found
        try:
            with transaction.atomic():
                return super().create(request, *args, **kwargs)
        except (IntegrityError, serializers.ValidationError):
            # Two sends of the same offline visit arrived together: the first one won.
            if (found := existing()) is not None:
                return found
            raise

    def perform_create(self, serializer):
        visit = serializer.save(created_by=self.request.user, sales=self.request.user)
        transaction.on_commit(lambda: send_visit_confirmation.delay(visit.id))
        owes = visit.copies * visit.price - visit.paid
        N.tell_roles([OWNER], f"{visit.sales.display_name} sold {visit.copies:,} copies to {visit.school.name}",
                     f"{visit.exam.name}: paid UGX {visit.paid:,}" + (f", owes UGX {owes:,}" if owes > 0 else "") + f". Delivery note {visit.note_no}.",
                     "/owner/fraud", photos=[N.photo_url(visit.note_photo)])
        if visit.price_status == Visit.PriceStatus.PENDING:
            N.tell_roles([OWNER], f"Discount needs your approval: {visit.school.name}",
                         f"{visit.sales.display_name} sold at UGX {visit.price:,} instead of {visit.exam.price:,}. Reason: {visit.price_reason}",
                         "/owner", Notification.Level.ACTION)
        N.check_findings()

    @action(detail=False, methods=["post"], url_path="batch")
    def batch(self, request):
        """One school visit with several classes, entered as a table: one delivery note, one photo, one payment.
        Each class is saved as its own sale; the money paid fills the classes in order."""
        import json
        import uuid

        try:
            raw = json.loads(request.data.get("lines") or "[]")
            lines = [{"exam": int(x["exam"]), "copies": int(x.get("copies") or 0), "serials": str(x.get("serials") or "")}
                     for x in raw if int(x.get("copies") or 0) > 0]
        except (ValueError, TypeError, KeyError):
            return Response({"detail": "The classes could not be read."}, status=400)
        if not lines:
            return Response({"copies": ["Enter the copies sold for at least one class."]}, status=400)
        if len({x["exam"] for x in lines}) != len(lines):
            return Response({"detail": "A class is listed twice."}, status=400)
        try:
            base = uuid.UUID(str(request.data.get("client_id"))) if request.data.get("client_id") else uuid.uuid4()
        except ValueError:
            base = uuid.uuid4()
        ids = [uuid.uuid5(base, str(i)) for i in range(len(lines))]
        found = list(Visit.all_objects.filter(client_id__in=ids, sales=request.user).order_by("id"))
        if found:  # an offline retry: answer with what was saved
            return Response({"id": found[0].id, "ids": [v.id for v in found]}, status=200)

        exams = {e.id: e for e in Exam.objects.filter(id__in=[x["exam"] for x in lines])}
        if len(exams) != len(lines):
            return Response({"detail": "One of the exams was not found."}, status=400)
        try:
            paid = int(request.data.get("paid") or 0)
        except ValueError:
            return Response({"paid": ["Enter the amount paid as a number."]}, status=400)
        total = sum(x["copies"] * exams[x["exam"]].price for x in lines)
        if paid < 0 or paid > total:
            return Response({"paid": [f"Paid can't be more than the total of UGX {total:,}."]}, status=400)

        shared = {k: v for k, v in request.data.items() if k not in ("lines", "paid", "client_id", "note_photo", "exam", "copies", "serials", "classes")}
        new_school = {k.split(".", 1)[1]: v for k, v in shared.items() if k.startswith("new_school.")}
        shared = {k: v for k, v in shared.items() if not k.startswith("new_school.")}
        if new_school:
            shared["new_school"] = new_school
        saved, left = [], paid
        try:
            with transaction.atomic():
                for i, line in enumerate(lines):
                    share = min(left, line["copies"] * exams[line["exam"]].price)
                    left -= share
                    data = {**shared, "exam": line["exam"], "copies": line["copies"], "serials": line["serials"],
                            "paid": share, "client_id": str(ids[i])}
                    if saved:
                        data["school"] = saved[0].school_id
                        data["note_no"] = saved[0].note_no  # one delivery note for the whole visit
                        data.pop("new_school", None)
                    else:
                        data["note_photo"] = request.data.get("note_photo")
                    ser = self.get_serializer(data=data, context={**self.get_serializer_context(), "same_delivery": bool(saved)})
                    try:
                        ser.is_valid(raise_exception=True)
                    except serializers.ValidationError as e:
                        name = exams[line["exam"]].name
                        detail = e.detail if isinstance(e.detail, dict) else {"detail": e.detail}
                        # Problems with one class's copies or serials name the class; the rest are about the whole visit.
                        raise serializers.ValidationError({k: [f"{name}: {m}" for m in v] if k in ("copies", "serials", "exam", "non_field_errors") and isinstance(v, list) else v
                                                           for k, v in detail.items()})
                    v = ser.save(created_by=request.user, sales=request.user)
                    if saved and saved[0].note_photo:
                        v.note_photo = saved[0].note_photo.name
                        v.save(update_fields=["note_photo"])
                    saved.append(v)
        except IntegrityError:
            found = list(Visit.all_objects.filter(client_id__in=ids, sales=request.user).order_by("id"))
            if found:
                return Response({"id": found[0].id, "ids": [v.id for v in found]}, status=200)
            raise
        first = saved[0]
        transaction.on_commit(lambda: send_visit_confirmation.delay(first.id, True))
        copies = sum(v.copies for v in saved)
        owes = total - paid
        N.tell_roles([OWNER], f"{first.sales.display_name} sold {copies:,} copies to {first.school.name}",
                     ", ".join(f"{v.exam.name} {v.copies:,}" for v in saved) + f". Paid UGX {paid:,}"
                     + (f", owes UGX {owes:,}" if owes > 0 else "") + f". Delivery note {first.note_no}.",
                     "/owner/fraud", photos=[N.photo_url(first.note_photo)] if first.note_photo else [])
        N.check_findings()
        return Response({"id": first.id, "ids": [v.id for v in saved], "note_no": first.note_no}, status=201)

    @action(detail=True, methods=["post"], url_path="photo")
    def photo(self, request, pk=None):
        """Add the photo of the signed delivery note or signed invoice after the visit.
        It goes on every class of that delivery. A photo already there is never replaced."""
        visit = self.get_object()
        if role_of(request) == SALES and visit.sales_id != request.user.id:
            return Response(status=403)
        file = request.data.get("note_photo")
        if not file:
            return Response({"note_photo": ["Choose the photo."]}, status=400)
        same = Visit.objects.filter(school=visit.school, sales=visit.sales, date=visit.date, note_no=visit.note_no)
        if any(v.note_photo for v in same):
            return Response({"note_photo": ["This delivery already has its signed photo."]}, status=400)
        visit.note_photo = file
        visit.save(update_fields=["note_photo"])
        same.exclude(pk=visit.pk).update(note_photo=visit.note_photo.name)
        N.tell_roles([OWNER], f"Signed delivery photo added: {visit.school.name}", f"Delivery note {visit.note_no} by {visit.sales.display_name}.",
                     "/owner/fraud", photos=[N.photo_url(visit.note_photo)])
        return Response(self.get_serializer(visit).data)

    def get_permissions(self):
        if self.action == "photo":
            return [roles(SALES, OWNER)()]
        if self.action == "decide_price":
            return [roles(OWNER)()]
        return super().get_permissions()

    @action(detail=True, methods=["post"], url_path="decide-price")
    def decide_price(self, request, pk=None):
        visit = self.get_object()
        decision = request.data.get("status")
        if decision not in (Visit.PriceStatus.APPROVED, Visit.PriceStatus.REJECTED):
            return Response({"detail": "Status must be approved or rejected."}, status=400)
        visit.price_status, visit.price_decided_by = decision, request.user
        visit.save(update_fields=["price_status", "price_decided_by"])
        N.tell([visit.sales], f"Discount {'approved' if decision == Visit.PriceStatus.APPROVED else 'rejected'} for {visit.school.name}",
               "" if decision == Visit.PriceStatus.APPROVED else f"Collect the school's debt at the set price of UGX {visit.exam.price:,} a copy.",
               "/field", Notification.Level.INFO if decision == Visit.PriceStatus.APPROVED else Notification.Level.ACTION)
        return Response(self.get_serializer(visit).data)


class PaymentViewSet(CreateListViewSet):
    serializer_class = S.PaymentSerializer
    permission_classes = [roles(OWNER, SALES)]

    def get_queryset(self):
        qs = Payment.objects.select_related("visit__school", "created_by")
        return qs.filter(visit__sales=self.request.user) if role_of(self.request) == SALES else qs

    def perform_create(self, serializer):
        visit = serializer.validated_data["visit"]
        is_sales = role_of(self.request) == SALES
        if is_sales and visit.sales_id != self.request.user.id:
            raise serializers.ValidationError("You can only record payments for your own schools.")
        p = serializer.save(created_by=self.request.user, sales=self.request.user if is_sales else None)
        N.tell_roles([OWNER], f"{p.visit.school.name} paid UGX {p.amount:,} of its debt", f"Recorded by {self.request.user.display_name}.", "/debts",
                     exclude=self.request.user)


class CashViewSet(CreateListViewSet):
    serializer_class = S.CashSerializer
    permission_classes = [roles(OWNER, STORE, read=(SALES,))]

    def get_queryset(self):
        qs = CashHandover.objects.select_related("sales", "created_by")
        return qs.filter(sales=self.request.user) if role_of(self.request) == SALES else qs

    def perform_create(self, serializer):
        c = serializer.save(created_by=self.request.user)
        N.tell([c.sales], f"{self.request.user.display_name} recorded UGX {c.amount:,} cash from you", "If that's not what you handed over, tell the owner.", "/field")


class HandoverViewSet(CreateListViewSet):
    serializer_class = S.OwnerHandoverSerializer
    permission_classes = [roles(STORE, read=(OWNER,))]
    queryset = OwnerHandover.objects.select_related("created_by")

    def get_permissions(self):
        if self.action == "confirm":
            return [roles(OWNER)()]
        return super().get_permissions()

    def perform_create(self, serializer):
        h = serializer.save(created_by=self.request.user)
        N.tell_roles([OWNER], f"{self.request.user.display_name} says they handed you UGX {h.amount:,}",
                     f"{h.method}{' · ' + h.ref if h.ref else ''}. Confirm once you have it.", "/cash", Notification.Level.ACTION)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        h = self.get_object()
        if not h.confirmed_at:
            h.confirmed_at, h.confirmed_by = timezone.now(), request.user
            h.save(update_fields=["confirmed_at", "confirmed_by"])
            if h.created_by:
                N.tell([h.created_by], f"The owner confirmed receiving UGX {h.amount:,}", "", "/cash")
        return Response(self.get_serializer(h).data)


class PaperViewSet(CreateListViewSet):
    serializer_class = S.PaperSerializer
    permission_classes = [roles(OWNER)]
    queryset = PaperIssue.objects.all()


class SchoolCheckViewSet(CreateListViewSet):
    serializer_class = S.SchoolCheckSerializer
    permission_classes = [roles(OWNER)]
    queryset = SchoolCheck.objects.select_related("school")


class MomoViewSet(BranchScoped, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = S.MomoLineSerializer
    permission_classes = [roles(OWNER)]
    queryset = MomoLine.objects.all()

    @action(detail=False, methods=["post"])
    def paste(self, request):
        """One payment per line: transaction ID, then amount (any separator)."""
        added = skipped = 0
        for line in str(request.data.get("text", "")).splitlines():
            line = re.sub(r"(?<=\d),(?=\d{3}\b)", "", line)  # 30,000 -> 30000
            toks = [t for t in re.split(r"[\s,;\t|]+", line.strip()) if t]
            if not toks:
                continue
            tx = next((t for t in toks if re.search(r"\d", t) and not re.fullmatch(r"[\d,]+(\.\d+)?", t) and len(re.sub(r"[^0-9A-Za-z]", "", t)) >= 6), None) \
                or next((t for t in toks if re.fullmatch(r"\d{8,}", t)), None)
            amount = next((t.replace(",", "") for t in toks if t != tx and re.fullmatch(r"\d+(\.\d+)?", t.replace(",", ""))), None)
            if not tx or not amount:
                continue
            # Transaction IDs are unique across the business, so look in every branch.
            _, created = MomoLine.unscoped.get_or_create(tx_id=tx.upper(), defaults={"amount": int(float(amount)), "created_by": request.user})
            added, skipped = added + created, skipped + (not created)
        if not added and not skipped:
            return Response({"detail": "No lines read. Put one payment per line: transaction ID, then amount."}, status=400)
        return Response({"added": added, "already_there": skipped})


class CorrectionViewSet(CreateListViewSet):
    serializer_class = S.CorrectionSerializer

    def get_queryset(self):
        qs = CorrectionRequest.objects.filter(resolved_at__isnull=True).select_related("created_by")
        return qs if is_boss(self.request) else qs.filter(created_by=self.request.user)

    def get_permissions(self):
        if self.action == "dismiss":
            return [roles(OWNER)()]
        return [IsAuthenticated()]

    def perform_create(self, serializer):
        c = serializer.save(created_by=self.request.user)
        N.tell_roles([OWNER], f"{self.request.user.display_name} reported a mistake", c.reason, "/owner", Notification.Level.ACTION, exclude=self.request.user)

    @action(detail=True, methods=["post"])
    def dismiss(self, request, pk=None):
        c = self.get_object()
        c.resolved_at, c.resolution = timezone.now(), "dismissed"
        c.save(update_fields=["resolved_at", "resolution"])
        return Response({"ok": True})


# ---------- owner actions ----------
@api_view(["POST"])
@permission_classes([roles(OWNER)])
def cancel_record(request):
    model = CANCELLABLE.get(request.data.get("type"))
    reason = str(request.data.get("reason", "")).strip()
    if not model or not reason:
        return Response({"detail": "Give the record type, id and a reason."}, status=400)
    obj = model.objects.filter(pk=request.data.get("id")).first()
    if not obj:
        return Response({"detail": "That record is already cancelled or does not exist."}, status=404)
    exam = obj if isinstance(obj, Exam) else getattr(obj, "exam", None) or getattr(getattr(obj, "visit", None), "exam", None)
    if exam is not None and exam.closed_at:
        return Response({"detail": f"{exam.name} is closed, so its records are locked. Reopen it first."}, status=400)
    obj.cancelled_at, obj.cancelled_by, obj.cancel_reason = timezone.now(), request.user, reason[:300]
    obj.save(update_fields=["cancelled_at", "cancelled_by", "cancel_reason"])
    CorrectionRequest.objects.filter(target_type=request.data.get("type"), target_id=obj.pk, resolved_at__isnull=True) \
        .update(resolved_at=timezone.now(), resolution="cancelled")
    return Response({"ok": True})


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def cancelled_records(request):
    rows = []
    for key, model in CANCELLABLE.items():
        for obj in model.all_objects.filter(cancelled_at__isnull=False).order_by("-cancelled_at")[:20]:
            rows.append({"type": key, "id": obj.pk, "label": str(obj) if key == "exam" else f"{model._meta.verbose_name} #{obj.pk}",
                         "reason": obj.cancel_reason, "cancelled_at": obj.cancelled_at,
                         "by": obj.cancelled_by.display_name if obj.cancelled_by else ""})
    rows.sort(key=lambda r: r["cancelled_at"], reverse=True)
    return Response(rows[:40])


@api_view(["GET", "POST"])
@permission_classes([roles(OWNER)])
def stock_counts(request):
    if request.method == "POST":
        L = Ledger()
        items = [i for i in request.data.get("items", []) if str(i.get("counted", "")).strip() != ""]
        paper = request.data.get("paper_counted")
        if not items and paper in (None, ""):
            return Response({"detail": "Enter at least one count."}, status=400)
        with transaction.atomic():
            count = StockCount.objects.create(
                created_by=request.user,
                paper_counted=int(paper) if paper not in (None, "") else None,
                paper_expected=L.paper_stats()["left"] if paper not in (None, "") else None)
            for i in items:
                exam = Exam.objects.get(pk=i["exam"])
                StockCountItem.objects.create(count=count, exam=exam, counted=int(i["counted"]), expected=L.exam_stats(exam)["in_store"])
    data = [{"id": c.id, "created_at": c.created_at, "paper_counted": c.paper_counted, "paper_expected": c.paper_expected,
             "items": [{"exam": it.exam.name, "counted": it.counted, "expected": it.expected} for it in c.items.all()]}
            for c in StockCount.objects.prefetch_related("items__exam")[:10]]
    return Response(data)


# ---------- summaries for each screen ----------
@api_view(["GET"])
@permission_classes([roles(OWNER)])
def overview(request):
    L = Ledger()
    data = L.overview()
    data["pending_prices"] = S.VisitSerializer(
        Visit.objects.filter(price_status=Visit.PriceStatus.PENDING).select_related("exam", "school", "sales").prefetch_related("payments"),
        many=True, context={"request": request}).data
    data["corrections"] = S.CorrectionSerializer(CorrectionRequest.objects.filter(resolved_at__isnull=True), many=True).data
    data["findings"] = audit(L)["findings"]
    return Response(data)


@api_view(["GET"])
@permission_classes([roles(OWNER)])
def audit_view(request):
    L = Ledger()
    result = audit(L)
    result["paper"] = L.paper_stats()
    recs = L.momo_records()
    ids = {r["id"] for r in recs}
    result["momo"] = {"statement_count": MomoLine.objects.count(), "recorded_count": len(recs),
                      "unmatched_statement": S.MomoLineSerializer(MomoLine.objects.exclude(tx_id__in=ids)[:20], many=True).data}
    result["weekly_schools"] = []
    for s in weekly_schools():
        vs = [v for v in L.visits if v.school_id == s.id]
        result["weekly_schools"].append({
            "id": s.id, "name": s.name, "contact": " · ".join(x for x in [s.contact, s.phone, s.district] if x),
            "copies": sum(v.copies for v in vs), "value": sum(L.visit_value(v) for v in vs),
            "paid": sum(v.paid for v in vs) + sum(p.amount for p in L.payments if p.visit_id in {v.id for v in vs}),
            "sellers": ", ".join(sorted({L.name(v.sales_id) for v in vs})),
            "serials": "; ".join(v.serials for v in vs if v.serials)})
    result["recent_sales"] = S.VisitSerializer(Visit.objects.select_related("exam", "school", "sales").prefetch_related("payments")[:15],
                                               many=True, context={"request": request}).data
    return Response(result)


@api_view(["GET"])
@permission_classes([roles(OWNER, STORE)])
def store_summary(request):
    L = Ledger()
    exams = []
    # While a term exam is closing, the store keeper does a final blind count, so they don't see what should be left.
    closing = set(ExamSeries.objects.filter(closing_started_at__isnull=False, closed_at__isnull=True).values_list("id", flat=True))
    blind = role_of(request) == STORE
    retry = dict(StoreCountTry.objects.order_by("created_at").values_list("exam_id", "qty"))
    for e in sorted(L.exams.values(), key=lambda x: x.created_at, reverse=True):
        st = L.exam_stats(e)
        printed = L.print_for(e.id)
        hide = blind and e.series_id in closing
        # (Counted, issued and returned would add up to it, so they are hidden too.)
        exams.append({"id": e.id, "name": e.name, "numbered": e.numbered, "level": e.level, **({"counted": None, "issued": None, "returned": None, "in_store": None}
                      if hide else {"counted": st["counted"], "issued": st["issued"], "returned": st["returned"], "in_store": st["in_store"]}),
                      "final_count": hide,
                      # Blind count: the store keeper never sees the printer's figure.
                      "to_count": bool(printed) and st["counted"] is None and not e.closed_at, "closed": bool(e.closed_at),
                      "printed_at": printed.done_at if printed else None,
                      "disputed": any(r.exam_id == e.id and r.disputed for r in L.receipts),
                      "count_again": not hide and st["counted"] is None and e.id in retry,
                      "last_try": retry.get(e.id) if not hide and st["counted"] is None else None})
    sales = []
    for u in L.sales_people():
        st = L.sales_stats(u.id)
        sales.append({"id": u.id, "name": u.display_name, "cash_held": st["cash_held"],
                      "holding": {str(k): v for k, v in st["per_exam"].items() if v > 0}})
    # Started but not yet posted by the printer, so the store knows what's coming (no counts shown).
    printing = [{"exam": L.exams[p.exam_id].name, "started_at": p.started_at, "printer": L.name(p.created_by_id)}
                for p in L.prints if not p.done_at and p.exam_id in L.exams]
    return Response({"exams": exams, "sales": sales, "store_cash": L.store_cash(), "printing": printing})


@api_view(["GET"])
@permission_classes([roles(SALES)])
def field_summary(request):
    L = Ledger()
    st = L.sales_stats(request.user.id)
    holding = [{"exam": k, "name": L.exams[k].name, "qty": v, "price": L.exams[k].price, "numbered": L.exams[k].numbered, "level": L.exams[k].level}
               for k, v in st["per_exam"].items() if v > 0 and k in L.exams and not L.exams[k].closed_at]
    pending = S.IssueSerializer(Issue.objects.filter(id__in=st["pending_issues"]).select_related("exam", "sales", "created_by", "handed_by"), many=True,
                                context={"request": request}).data
    # Not "not_accepted": that would tell the sales person how many were issued before they count.
    pend = Return.objects.filter(id__in=st["pending_returns"]).select_related("exam", "created_by")
    returns = S.ReturnSerializer([x for x in pend if x.counted_at], many=True, context={"request": request}).data
    handed_back = S.ReturnSerializer([x for x in pend if not x.counted_at], many=True, context={"request": request}).data
    return Response({**{k: v for k, v in st.items() if k not in ("per_exam", "pending_issues", "not_accepted", "pending_returns")},
                     "holding_by_exam": holding, "pending_issues": pending, "pending_returns": returns,
                     "handed_back": handed_back})


@api_view(["GET"])
@permission_classes([roles(OWNER, SALES)])
def debts(request):
    L = Ledger()
    visits = L.visits if is_boss(request) else [v for v in L.visits if v.sales_id == request.user.id]
    today = timezone.localdate()
    by_school = {}
    for v in visits:
        d = L.visit_debt(v)
        if d <= 0:
            continue
        row = by_school.setdefault(v.school_id, {"id": v.school_id, "school": v.school.name, "district": v.school.district, "contact": v.school.contact,
                                                 "phone": v.school.phone, "total": 0, "visits": []})
        row["total"] += d
        age = (today - v.date).days
        row["visits"].append({"id": v.id, "exam": v.exam.name, "copies": v.copies, "price": v.price, "debt": d, "date": v.date,
                              "due": v.due, "overdue": bool(v.due and v.due < today), "age_days": age, "sales": L.name(v.sales_id)})
    rows = sorted(by_school.values(), key=lambda r: r["total"], reverse=True)
    # Notes and promises, the date to chase, the ready-written WhatsApp reminder, and automatic reminders sent.
    from .models import DebtNote, WhatsAppMessage
    from .reminders import debtors
    from .whatsapp import intl, reminder_text, whatsapp_enabled
    chase = {r["school"].id: r for r in debtors(L, today)}
    notes, sent = {}, {}
    for n in DebtNote.objects.filter(school_id__in=by_school.keys()).select_related("created_by").order_by("-created_at"):
        notes.setdefault(n.school_id, []).append({"id": n.id, "text": n.text, "promised_amount": n.promised_amount, "promised_date": n.promised_date,
                                                  "by": n.created_by.display_name if n.created_by else "", "created_at": n.created_at})
    for m in WhatsAppMessage.objects.filter(school_id__in=by_school.keys()).order_by("-created_at"):
        sent.setdefault(m.school_id, []).append({"kind": m.kind, "status": m.status, "created_at": m.created_at})
    for r in rows:
        c = chase.get(r["id"], {})
        due = c.get("due")
        r["chase_date"] = due
        r["overdue"] = bool(due and due < today)
        r["broken_promise"] = c.get("broken", "")
        r["notes"] = notes.get(r["id"], [])[:10]
        r["whatsapp_sent"] = sent.get(r["id"], [])[:5]
        r["wa_phone"] = intl(r["phone"])
        r["reminder_text"] = reminder_text(r["school"], r["total"], due, bool(due and due < today))
    ageing = {"under_30": 0, "30_60": 0, "over_60": 0}
    for r in rows:
        for v in r["visits"]:
            ageing["under_30" if v["age_days"] < 30 else "30_60" if v["age_days"] <= 60 else "over_60"] += v["debt"]
    return Response({"schools": rows, "total": sum(r["total"] for r in rows), "ageing": ageing, "auto_whatsapp": whatsapp_enabled()})


@api_view(["POST"])
@permission_classes([roles(OWNER, SALES)])
def add_debt_note(request):
    """Record what a debtor said, optionally a promise: amount and date."""
    from datetime import datetime

    from .models import DebtNote
    school = School.objects.filter(pk=request.data.get("school")).first()
    if not school:
        return Response({"school": "Choose the school."}, status=400)
    if role_of(request) == SALES and not Visit.objects.filter(school=school, sales=request.user).exists():
        return Response({"detail": "You can only add notes for schools you sold to."}, status=403)
    text = str(request.data.get("text", "")).strip()[:500]
    if not text:
        return Response({"text": "Write what the school said."}, status=400)
    amount, date = request.data.get("promised_amount"), request.data.get("promised_date")
    try:
        amount = int(amount) if amount not in (None, "") else None
        date = datetime.strptime(date, "%Y-%m-%d").date() if date else None
    except (TypeError, ValueError):
        return Response({"detail": "Check the promised amount and date."}, status=400)
    if date and date < timezone.localdate():
        return Response({"promised_date": "The promised date can't be in the past."}, status=400)
    n = DebtNote.objects.create(school=school, text=text, promised_amount=amount, promised_date=date, created_by=request.user)
    if date or amount:
        N.tell_roles([OWNER], f"{school.name} promised to pay" + (f" UGX {amount:,}" if amount else "") + (f" by {date:%d %b}" if date else ""),
                     f"“{text}” (noted by {request.user.display_name})", "/debts", exclude=request.user)
    return Response({"id": n.id}, status=201)


@api_view(["GET"])
@permission_classes([roles(OWNER, STORE)])
def cash_summary(request):
    L = Ledger()
    mine = role_of(request) == STORE
    return Response({
        "store": L.store_cash(request.user.id if mine else None),
        "keepers": [] if mine else L.store_keepers(),
        "sales": [{"id": u.id, "name": u.display_name, **{k: L.sales_stats(u.id)[k] for k in ("cash_collected", "handed", "cash_held")}}
                  for u in L.sales_people()],
    })


# ---------- webhooks (no login; protected by shared tokens) ----------
def _token_ok(request, expected):
    given = request.headers.get("X-Webhook-Token") or request.query_params.get("token", "")
    return bool(expected) and hmac.compare_digest(given, expected)


@api_view(["POST"])
@permission_classes([AllowAny])
def momo_webhook(request):
    """Payment provider calls this for each payment into the business number."""
    if not _token_ok(request, settings.MOMO_WEBHOOK_TOKEN):
        return Response(status=status.HTTP_403_FORBIDDEN)
    tx, amount = str(request.data.get("transaction_id", "")).strip().upper(), request.data.get("amount")
    if not tx or amount in (None, ""):
        return Response({"detail": "transaction_id and amount are required"}, status=400)
    MomoLine.unscoped.get_or_create(tx_id=tx, defaults={"amount": int(float(amount)), "payer": str(request.data.get("payer", ""))[:60],
                                                       "received_at": timezone.now(), "source": "webhook"})
    return Response({"ok": True})


@api_view(["POST"])
@permission_classes([AllowAny])
def sms_inbound(request):
    """Africa's Talking forwards school replies here: '1' = correct, '2' = not correct."""
    if not _token_ok(request, settings.SMS_WEBHOOK_TOKEN):
        return Response(status=status.HTTP_403_FORBIDDEN)
    phone, text = str(request.data.get("from", "")), str(request.data.get("text", "")).strip()
    digits = re.sub(r"\D", "", phone)[-9:]
    visit = next((v for v in Visit.objects.select_related("school").order_by("-created_at")[:300]
                  if digits and re.sub(r"\D", "", v.school.phone)[-9:] == digits and not v.confirmation), None)
    if not visit:
        return Response({"ok": True, "matched": False})
    answer = "confirmed" if text.startswith("1") else "disputed" if text.startswith("2") else ""
    if answer:
        # One delivery note can cover several classes: the reply answers for all of them.
        Visit.objects.filter(school=visit.school, sales=visit.sales, note_no=visit.note_no, date=visit.date,
                             confirmation="").update(confirmation=answer)
        SchoolCheck.objects.create(kind=SchoolCheck.Kind.SMS, school=visit.school, visit=visit,
                                   result=SchoolCheck.Result.MATCH if answer == "confirmed" else SchoolCheck.Result.MISMATCH,
                                   note=f"SMS reply: {text[:100]}")
    return Response({"ok": True, "matched": True})


# ---------- in-app notifications ----------
@api_view(["GET"])
def notifications(request):
    from .reminders import maybe_run
    from .weekly import maybe_send
    maybe_run()
    maybe_send()
    qs = Notification.objects.filter(recipient=request.user)
    after = request.query_params.get("after")
    items = list((qs.filter(id__gt=after) if after and after.isdigit() else qs)[:50])
    return Response({
        "unread": qs.filter(read_at__isnull=True).count(),
        "items": [{"id": n.id, "level": n.level, "title": n.title, "body": n.body, "link": n.link, "photos": n.photos,
                   "created_at": n.created_at, "read": bool(n.read_at)} for n in items],
    })


@api_view(["POST"])
def notifications_read(request):
    qs = Notification.objects.filter(recipient=request.user, read_at__isnull=True)
    ids = request.data.get("ids")
    if isinstance(ids, list):
        qs = qs.filter(id__in=[i for i in ids if isinstance(i, int)])
    qs.update(read_at=timezone.now())
    return Response({"ok": True})


# ---------- smart checks ----------
@api_view(["GET"])
@permission_classes([roles(OWNER)])
def smart_view(request):
    from .smart import smart_for_screen
    return Response(smart_for_screen())


from rest_framework.views import APIView  # noqa: E402


class SmartDismiss(APIView):
    """Mark an unusual entry as fine, so it stops showing."""
    permission_classes = [roles(OWNER)]
    branch_free = True

    def post(self, request):
        from .models import SmartFlag
        key = str(request.data.get("key", ""))[:80]
        if not key:
            return Response({"key": "Which entry?"}, status=400)
        SmartFlag.objects.get_or_create(key=key, defaults={"dismissed_by": request.user})
        return Response({"ok": True})
