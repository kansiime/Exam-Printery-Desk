"""Start fresh: every business record goes; users, branches, Settings and term dates stay."""
from datetime import date

import pytest
from django.apps import apps
from rest_framework.test import APIClient

from accounts.models import Branch, User
from printery.models import BranchSettings, Exam, Notification, School, SchoolTerm, StoredFile, Visit
from printery.tests.test_class_sheet import flow_with_classes
from printery.tests.test_flow import api, team  # noqa: F401

pytestmark = pytest.mark.django_db


def go(client, **over):
    body = {"backup": True, "confirm": "DELETE", "password": "secret-pass-1", **over}
    return client.post("/api/start-fresh/", body, format="json")


def test_deletes_records_and_keeps_people_and_setup(api, team, django_capture_on_commit_callbacks):
    flow_with_classes(api, team)
    SchoolTerm.objects.create(year=2027, term=1, starts=date(2027, 2, 1), ends=date(2027, 4, 30))
    settings_rows = BranchSettings.objects.count()
    users = User.objects.count()
    assert Visit.objects.exists() and StoredFile.objects.exists()
    owner = APIClient()
    owner.force_authenticate(team["owner"])
    with django_capture_on_commit_callbacks(execute=True):
        r = go(owner)
    assert r.status_code == 200, r.data
    assert r.data["total"] > 0
    for m in apps.get_app_config("printery").get_models():
        if m.__name__ in ("SchoolTerm", "BranchSettings", "PushSubscription", "PushKeys", "HistoricalSchoolTerm",
                          "HistoricalBranchSettings", "Notification"):
            continue
        assert not m._base_manager.exists(), m.__name__
    assert User.objects.count() == users and SchoolTerm.objects.count() == 1 and BranchSettings.objects.count() == settings_rows
    assert list(Notification.objects.values_list("title", flat=True)) == ["Owner deleted all records to start fresh"]
    # The app still works after: a new order can be placed.
    assert api["owner"].post("/api/exams/", {"name": "Fresh", "ordered_qty": 5, "price": 1000}, format="json").status_code == 201


def test_only_super_admin_with_password_and_confirmation(api, team):
    flow_with_classes(api, team)
    owner = APIClient()
    owner.force_authenticate(team["owner"])
    assert go(owner, backup=False).status_code == 400
    assert go(owner, confirm="delete").status_code == 400
    assert go(owner, password="wrong").status_code == 400
    branch = Branch.objects.create(name="Kampala")
    mgr = User.objects.create_user("mgr", password="secret-pass-1", role="manager", branch=branch)
    m = APIClient()
    m.force_authenticate(mgr)
    assert go(m).status_code == 403
    assert go(api["store"]).status_code == 403
    assert Exam.objects.exists() and School.objects.exists()
