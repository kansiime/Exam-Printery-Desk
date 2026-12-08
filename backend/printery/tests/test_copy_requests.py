"""Sales people and store keepers ask for more copies; the manager approves (placing the print order) or turns it down."""
from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import Branch, User
from printery.models import CopyRequest, Exam, Notification
from printery.tests.test_branches import PW, branch_team
from printery.tests.test_flow import client_for, post

pytestmark = pytest.mark.django_db


@pytest.fixture
def kla():
    admin = User.objects.create_user("boss", password=PW, role="owner", first_name="Boss")
    a, b = Branch.objects.create(name="Kampala"), Branch.objects.create(name="Mbarara")
    ta, aa = branch_team(a, "a")
    tb, ab = branch_team(b, "b")
    sid = post(aa["owner"], "/api/series/", {"kind": "BOT", "term": 3, "year": 2026, "lower_price": 1000, "upper_price": 1500,
                                            "numbered": False, "lines": [{"level": "P7", "qty": 400, "pages": 12},
                                                                         {"level": "P6", "qty": 400, "pages": 10}]})["id"]
    p7 = Exam.objects.get(series_id=sid, level="P7")
    return {"ta": ta, "aa": aa, "tb": tb, "ab": ab, "sid": sid, "p7": p7, "admin": client_for(admin)}


def test_a_request_approved_becomes_an_extra_order(kla, django_capture_on_commit_callbacks):
    aa, ta, p7 = kla["aa"], kla["ta"], kla["p7"]
    with django_capture_on_commit_callbacks(execute=True):
        r = post(aa["sales"], "/api/copy-requests/", {"exam": p7.id, "qty": 300, "schools": "Kireka Junior, St Mary's", "note": "They will pay cash"})
    assert r["status"] == "pending" and r["class_name"] == "BOT Term 3 2026 · P.7" and "standing" not in r
    alert = Notification.objects.get(recipient=ta["owner"])
    assert "asks for 300 more copies of BOT Term 3 2026 · P.7" in alert.title and "Kireka Junior" in alert.body

    # The manager sees how the class stands; the sales person doesn't.
    row = aa["owner"].get("/api/copy-requests/").data[0]
    assert row["standing"]["ordered"] == 400 and row["standing"]["in_store"] == 0
    assert "standing" not in aa["sales"].get("/api/copy-requests/").data[0]

    with django_capture_on_commit_callbacks(execute=True):
        done = post(aa["owner"], f"/api/copy-requests/{r['id']}/approve/", {"qty": 250, "note": "250 is enough for now"})
    assert done["status"] == "approved" and done["approved_qty"] == 250 and done["order"] == "BOT Term 3 2026 · P.7 (order 2)"
    extra = Exam.objects.get(series_id=kla["sid"], level="P7", order_no=2)
    assert extra.ordered_qty == 250 and extra.pages == 12 and "Asked for by Asales for Kireka Junior" in extra.note
    assert Notification.objects.filter(recipient=ta["printer"], title__startswith="New print order: BOT Term 3 2026").exists()
    told = Notification.objects.get(recipient=ta["sales"], title__contains="was approved")
    assert "approved 250 copies (you asked for 300)" in told.body
    assert aa["owner"].post(f"/api/copy-requests/{r['id']}/approve/", {}).status_code == 400  # only once


def test_turn_down_withdraw_and_who_may_do_what(kla, django_capture_on_commit_callbacks):
    aa, ab, p7 = kla["aa"], kla["ab"], kla["p7"]
    r = post(aa["store"], "/api/copy-requests/", {"exam": p7.id, "qty": 50})
    assert aa["owner"].post(f"/api/copy-requests/{r['id']}/decline/", {}).status_code == 400  # needs a reason
    with django_capture_on_commit_callbacks(execute=True):
        post(aa["owner"], f"/api/copy-requests/{r['id']}/decline/", {"note": "Enough copies are with sales people"})
    assert Notification.objects.filter(recipient=kla["ta"]["store"], title__contains="turned down").exists()
    assert Exam.objects.filter(series_id=kla["sid"], level="P7").count() == 1  # no order placed

    w = post(aa["sales"], "/api/copy-requests/", {"exam": p7.id, "qty": 10})
    assert post(aa["sales"], f"/api/copy-requests/{w['id']}/withdraw/", {})["status"] == "withdrawn"
    assert aa["printer"].post("/api/copy-requests/", {"exam": p7.id, "qty": 10}).status_code == 403
    assert aa["owner"].post("/api/copy-requests/", {"exam": p7.id, "qty": 10}).status_code == 403  # the manager just orders
    assert aa["sales"].post(f"/api/copy-requests/{w['id']}/approve/", {}).status_code == 403
    assert aa["sales"].post("/api/copy-requests/", {"exam": p7.id, "qty": 0}).status_code == 400
    # Another branch can't ask for this branch's exam, or see its requests.
    assert ab["sales"].post("/api/copy-requests/", {"exam": p7.id, "qty": 10}).status_code == 400
    assert ab["owner"].get("/api/copy-requests/").data == []


def test_super_admin_approves_from_all_branches_and_reminders(kla, django_capture_on_commit_callbacks):
    from printery.reminders import run_reminders
    r = post(kla["aa"]["sales"], "/api/copy-requests/", {"exam": kla["p7"].id, "qty": 100})
    CopyRequest.objects.filter(pk=r["id"]).update(created_at=timezone.now() - timedelta(hours=30))
    with django_capture_on_commit_callbacks(execute=True):
        run_reminders()
    assert Notification.objects.filter(recipient=kla["ta"]["owner"], title__startswith="Asales is waiting: 100 more copies").exists()
    done = post(kla["admin"], f"/api/copy-requests/{r['id']}/approve/", {})
    assert done["status"] == "approved"
    extra = Exam.unscoped.get(series_id=kla["sid"], level="P7", order_no=2)
    assert extra.branch.name == "Kampala" and extra.ordered_qty == 100


def test_closing_term_takes_no_requests(kla):
    post(kla["aa"]["owner"], f"/api/series/{kla['sid']}/close/", {"action": "start"})
    res = kla["aa"]["sales"].post("/api/copy-requests/", {"exam": kla["p7"].id, "qty": 10})
    assert res.status_code == 400 and "closing" in str(res.data)


def test_more_copies_of_another_exam(kla):
    aa = kla["aa"]
    mock = post(aa["owner"], "/api/exams/", {"name": "S.4 Maths Mock", "ordered_qty": 100, "price": 2000, "pages": 8, "sides": 1})
    r = post(aa["sales"], "/api/copy-requests/", {"exam": mock["id"], "qty": 40})
    assert post(aa["owner"], f"/api/copy-requests/{r['id']}/approve/", {})["order"] == "S.4 Maths Mock (more copies 1)"
    r = post(aa["sales"], "/api/copy-requests/", {"exam": mock["id"], "qty": 20})
    assert post(aa["owner"], f"/api/copy-requests/{r['id']}/approve/", {})["order"] == "S.4 Maths Mock (more copies 2)"
    assert Exam.objects.get(name="S.4 Maths Mock (more copies 2)").price == 2000
