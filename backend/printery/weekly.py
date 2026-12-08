"""Weekly reports, sent automatically.

Every Monday from 7am (settings WEEKLY_REPORT_DAY / WEEKLY_REPORT_HOUR) each person gets their own report for last
week, Monday to Sunday: sales people their sales report, store keepers their store report (blind, like their screen),
printers their printing report, branch managers their manager's report, and the super admin theirs for every branch.

Each PDF is kept (Weekly reports screen), the person is told in the app and on their phone, and, when email is set
up, it is emailed to them as a PDF. The manager is told their staff's reports are ready; the super admin gets one
message for the whole business. A missed Monday is caught up the next time this runs; nobody gets a week twice.

It runs with the reminders: every few minutes while anyone has the app open, or `python manage.py send_weekly_reports`.
"""
import logging
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.mail import EmailMessage
from django.db import IntegrityError
from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from accounts.models import Branch, User

from .branching import ALL, use_branch
from .models import Notification, WeeklyReport
from .notify import _send
from .permissions import is_admin, is_boss

log = logging.getLogger(__name__)
LINK = "/reports/weekly"
KIND_LABEL = {"sales": "Sales report", "store": "Store report", "printer": "Printing report", "manager": "Manager's report",
              "admin": "Business report"}


def due_week(now=None):
    """(Monday, Sunday) of the latest week whose report is due by now."""
    now = timezone.localtime(now or timezone.now())
    send_day = now.date() - timedelta(days=(now.weekday() - settings.WEEKLY_REPORT_DAY) % 7)
    if now < timezone.make_aware(datetime.combine(send_day, time(settings.WEEKLY_REPORT_HOUR)), now.tzinfo):
        send_day -= timedelta(days=7)  # this week's sending time hasn't come yet
    end = send_day - timedelta(days=send_day.weekday() + 1)  # the Sunday before the sending day
    return end - timedelta(days=6), end


def kind_of(user):
    if user.is_admin:
        return "admin"
    return {User.Role.SALES: "sales", User.Role.STORE: "store", User.Role.PRINTER: "printer", User.Role.MANAGER: "manager"}.get(user.role)


def build(user, start, end):
    """(pdf bytes, title) of this person's report, as they would download it themselves."""
    from .pdf import workbook_pdf
    kind = kind_of(user)
    with use_branch(ALL if kind == "admin" else user.branch_id):
        if kind == "sales":
            from .sales_report import sales_report, workbook
            r = sales_report(user, start, end)
            heading = f"Sales report: {r['name']}"
        elif kind == "store":
            from .store_report import store_report, workbook
            r = store_report(user, start, end, blind=True)
            heading = f"Store report: {r['name']}"
        elif kind == "printer":
            from .printer_report import printer_report, workbook
            r = printer_report(user, start, end)
            heading = f"Printer report: {r['name']}"
        else:
            from .manager_report import manager_report, workbook
            r = manager_report(user, start, end)
            heading = f"Manager's report: {r['name']}"
        sub = f"Week of {start:%d %b} to {end:%d %b %Y}" + (f" · {r['branch']}" if kind in ("manager", "admin") else "")
        return workbook_pdf(workbook(r), heading, sub), heading


def recipients():
    """Everyone active who has a report: staff in an active branch, and the super admin."""
    active = Branch.objects.filter(is_active=True).values_list("id", flat=True)
    people = User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(role=User.Role.OWNER) | Q(branch_id__in=active) | Q(branch__isnull=True))
    return [u for u in people.order_by("id") if kind_of(u)]


def email(report, pdf):
    user = report.user
    if not settings.EMAIL_HOST or not user.email:
        return
    try:
        msg = EmailMessage(
            f"{settings.BUSINESS_NAME}: your {KIND_LABEL[report.kind].lower()} for {report.start:%d %b} to {report.end:%d %b %Y}",
            f"Hello {user.first_name or user.display_name},\n\nYour report for last week is attached as a PDF. "
            f"You can also open it in the app under Weekly reports.\n\n{settings.BUSINESS_NAME}",
            to=[user.email])
        msg.attach(report.file.name.rsplit("/", 1)[-1], pdf, "application/pdf")
        msg.send()
        report.emailed_to = user.email
    except Exception as e:  # a bad address or a mail server problem must not stop the other reports
        log.exception("weekly report email to %s failed", user)
        report.email_error = str(e)[:300]
    report.save(update_fields=["emailed_to", "email_error"])


def send_weekly_reports(now=None, branch=None):
    """Make and send every report due and not sent yet. Returns how many were made. branch: only that branch's staff."""
    if not settings.WEEKLY_REPORTS:
        return 0
    start, end = due_week(now)
    done = set(WeeklyReport.objects.filter(start=start).values_list("user_id", flat=True))
    made = []
    for user in recipients():
        if user.id in done or (branch is not None and (user.is_admin or user.branch_id != branch)):
            continue
        try:
            pdf, heading = build(user, start, end)
            who = "".join(ch if ch.isalnum() else "-" for ch in user.display_name).strip("-")
            report = WeeklyReport(user=user, branch_id=None if user.is_admin else user.branch_id, kind=kind_of(user), start=start, end=end,
                                  title=heading)
            report.file.save(f"{report.kind}-report-{who}-{start}-to-{end}.pdf", ContentFile(pdf), save=False)
            try:
                report.save()
            except IntegrityError:
                continue  # made at the same moment by another run
        except Exception:
            log.exception("weekly report for %s failed", user)
            continue
        made.append(report)
        _send(user, f"Your {KIND_LABEL[report.kind].lower()} for last week is ready",
              f"{start:%d %b} to {end:%d %b %Y}. Open it under Weekly reports" + (", and it was emailed to you." if settings.EMAIL_HOST and user.email else "."),
              LINK, Notification.Level.INFO, None, f"weekly:{start}")
        email(report, pdf)

    # The manager hears that their staff's reports are ready; the super admin gets one message for everything.
    for manager in {r.user for r in made if r.kind == "manager"}:
        staff = [r for r in made if r.branch_id == manager.branch_id and r.user_id != manager.id]
        if staff:
            _send(manager, "Your staff's weekly reports are ready",
                  ", ".join(f"{r.user.display_name} ({KIND_LABEL[r.kind].lower()})" for r in staff) + ". Open them under Weekly reports.",
                  LINK, Notification.Level.INFO, None, f"weekly-staff:{start}")
    others = [r for r in made if r.kind != "admin"]
    if others:
        for admin in [u for u in recipients() if u.is_admin]:
            names = {}
            for r in others:
                names.setdefault(r.branch.name if r.branch else "No branch", []).append(r.user.display_name)
            _send(admin, f"Weekly reports sent: {start:%d %b} to {end:%d %b}",
                  f"{len(others)} reports. " + "; ".join(f"{b}: {', '.join(n)}" for b, n in sorted(names.items())) + ".",
                  LINK, Notification.Level.INFO, None, f"weekly-all:{start}:{len(others)}")
    return len(made)


def maybe_send(every_seconds=600):
    """Checked every few minutes while people use the app, so reports go out without a scheduler."""
    if cache.get("weekly-ran"):
        return
    cache.set("weekly-ran", True, every_seconds)
    try:
        send_weekly_reports()
    except Exception:
        log.exception("weekly reports failed")


# ---------- the Weekly reports screen ----------
def visible(request):
    """Your own; a manager also sees their branch's staff; the super admin everyone's (in the branch chosen, if one is)."""
    qs = WeeklyReport.objects.select_related("user", "branch")
    user = request.user
    if is_admin(request):
        from .branching import scope
        s = scope()
        return qs if s == ALL else qs.filter(Q(branch_id=s) | Q(user=user))
    if is_boss(request):
        return qs.filter(Q(branch_id=user.branch_id) | Q(user=user))
    return qs.filter(user=user)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def weekly_reports(request):
    rows = list(visible(request)[:300])
    return Response({
        "next": f"{settings.WEEKLY_REPORT_HOUR}:00 every {['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'][settings.WEEKLY_REPORT_DAY]}",
        "on": settings.WEEKLY_REPORTS, "email": bool(settings.EMAIL_HOST),
        "items": [{"id": r.id, "name": r.user.display_name, "mine": r.user_id == request.user.id, "kind": KIND_LABEL.get(r.kind, r.kind),
                   "branch": r.branch.name if r.branch else "", "start": r.start, "end": r.end, "created_at": r.created_at,
                   "emailed_to": r.emailed_to, "email_error": r.email_error} for r in rows],
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def weekly_report_file(request, report_id):
    from .pdf import pdf_response
    r = visible(request).filter(pk=report_id).first()
    if not r:
        return Response({"detail": "Not found."}, status=404)
    with r.file.open("rb") as f:
        return pdf_response(f.read(), r.file.name.rsplit("/", 1)[-1])


class Boss(BasePermission):
    message = "Only the super admin or a branch manager can do this."

    def has_permission(self, request, view):
        return is_boss(request)  # works while the super admin looks at every branch


@api_view(["POST"])
@permission_classes([Boss])
def weekly_send_now(request):
    """Send last week's reports now to anyone who hasn't had them (a manager: their own branch)."""
    made = send_weekly_reports(branch=None if is_admin(request) else request.user.branch_id)
    return Response({"made": made})
