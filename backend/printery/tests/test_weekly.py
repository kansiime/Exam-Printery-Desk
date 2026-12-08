"""Every person's report goes out automatically each week."""
from datetime import date, datetime

import pytest
from django.core import mail
from django.utils import timezone

from accounts.models import Branch, User
from printery.models import Notification, WeeklyReport
from printery.tests.test_branches import PW, branch_team
from printery.tests.test_flow import client_for, full_flow, sell

pytestmark = pytest.mark.django_db


def at(y, m, d, h):
    return timezone.make_aware(datetime(y, m, d, h, 0))


def test_due_week():
    from printery.weekly import due_week
    assert due_week(at(2026, 12, 7, 8)) == (date(2026, 11, 30), date(2026, 12, 6))   # Monday 8am: last week
    assert due_week(at(2026, 12, 7, 6)) == (date(2026, 11, 23), date(2026, 11, 29))  # Monday 6am: not yet, so the week before
    assert due_week(at(2026, 12, 10, 15)) == (date(2026, 11, 30), date(2026, 12, 6))  # Thursday: catch-up of last week


def test_everyone_gets_their_report_every_week(settings, django_capture_on_commit_callbacks):
    settings.WEEKLY_REPORTS, settings.EMAIL_HOST = True, "smtp.example.com"
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    from printery.weekly import send_weekly_reports
    admin = User.objects.create_user("boss", password=PW, role="owner", first_name="Boss", email="boss@example.com")
    kla = Branch.objects.create(name="Kampala")
    team, api = branch_team(kla, "a")
    User.objects.filter(pk=team["sales"].pk).update(email="musa@example.com")
    exam = full_flow(api, team)
    assert sell(api, exam, date="2026-12-02").status_code == 201

    with django_capture_on_commit_callbacks(execute=True):
        assert send_weekly_reports(at(2026, 12, 7, 8)) == 5  # manager, printer, store keeper, sales person, super admin
        assert send_weekly_reports(at(2026, 12, 7, 9)) == 0  # nobody gets a week twice
    reports = {r.user.username: r for r in WeeklyReport.objects.all()}
    assert {r.kind for r in reports.values()} == {"manager", "printer", "store", "sales", "admin"}
    assert all(r.start == date(2026, 11, 30) and r.end == date(2026, 12, 6) for r in reports.values())
    assert reports["asales"].file.read()[:4] == b"%PDF"
    # Emailed to those with an email address, as a PDF.
    assert sorted(m.to[0] for m in mail.outbox) == ["boss@example.com", "musa@example.com"]
    assert mail.outbox[0].attachments[0][2] == "application/pdf" and reports["asales"].emailed_to == "musa@example.com"
    # Told in the app; the manager hears about their staff, the super admin gets one message for everything.
    assert Notification.objects.filter(recipient=team["sales"], title__contains="sales report for last week").exists()
    assert Notification.objects.filter(recipient=team["owner"], title="Your staff's weekly reports are ready").exists()
    assert Notification.objects.filter(recipient=admin, title__startswith="Weekly reports sent").count() == 1

    # Who may open which.
    sales, manager, boss = client_for(team["sales"]), client_for(team["owner"]), client_for(admin)
    assert [x["kind"] for x in sales.get("/api/weekly-reports/").data["items"]] == ["Sales report"]
    assert len(manager.get("/api/weekly-reports/").data["items"]) == 4
    assert len(boss.get("/api/weekly-reports/").data["items"]) == 5
    store_id = reports["astore"].id
    assert sales.get(f"/api/weekly-reports/{store_id}/file/").status_code == 404
    res = manager.get(f"/api/weekly-reports/{store_id}/file/")
    assert res.status_code == 200 and res.content[:4] == b"%PDF"
    assert sales.post("/api/weekly-reports/send-now/").status_code == 403
    assert boss.post("/api/weekly-reports/send-now/").data == {"made": 0}


def test_switched_off(settings):
    settings.WEEKLY_REPORTS = False
    from printery.weekly import send_weekly_reports
    assert send_weekly_reports(at(2026, 12, 7, 8)) == 0
