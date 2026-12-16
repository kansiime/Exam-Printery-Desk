"""For now the copier meter reading and its photo are optional when printing."""
import pytest

from printery.tests.test_flow import api, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def test_print_without_meter_or_photo_and_the_reports_still_work(api, django_capture_on_commit_callbacks):
    e = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 50, "price": 1000})
    with django_capture_on_commit_callbacks(execute=True):
        run = post(api["printer"], "/api/prints/", {"exam": e["id"]}, fmt="multipart")
        assert run["meter_before"] is None
        r = api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": 50, "spoilt": 0}, format="multipart")
    assert r.status_code == 200, r.data
    done = api["owner"].get("/api/prints/").data
    done = done["results"] if isinstance(done, dict) else done
    assert done[0]["qty"] == 50 and done[0]["meter_after"] is None
    for url in ["/api/summary/audit/", "/api/smart/", "/api/printed/", "/api/class-sheet/?exam=%d" % e["id"]]:
        res = api["owner"].get(url)
        assert res.status_code == 200, (url, res.status_code)
    assert api["printer"].get("/api/printer-report/?period=all&file=xlsx").status_code == 200


def test_meter_after_still_cannot_be_lower_than_before(api):
    e = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 50, "price": 1000})
    run = post(api["printer"], "/api/prints/", {"exam": e["id"], "meter_before": 100}, fmt="multipart")
    r = api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": 50, "meter_after": 90}, format="multipart")
    assert r.status_code == 400


def test_super_admin_can_make_the_meter_needed_again(api):
    from printery.tests.test_flow import photo
    s = api["owner"].get("/api/settings/").data[0]
    assert s["meter_required"] is False
    assert api["printer"].get("/api/print-rules/").data == {"meter_required": False}
    r = api["owner"].patch("/api/settings/", {"branch": s["branch"], "meter_required": True}, format="json")
    assert r.status_code == 200 and r.data["meter_required"] is True
    assert api["printer"].get("/api/print-rules/").data == {"meter_required": True}
    e = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 50, "price": 1000})
    assert api["printer"].post("/api/prints/", {"exam": e["id"]}, format="multipart").status_code == 400
    run = post(api["printer"], "/api/prints/", {"exam": e["id"], "meter_before": 10, "photo_before": photo()}, fmt="multipart")
    assert api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": 50}, format="multipart").status_code == 400
    ok = api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": 50, "meter_after": 60, "photo_after": photo()}, format="multipart")
    assert ok.status_code == 200, ok.data


def test_a_branch_manager_cannot_change_it(api):
    from rest_framework.test import APIClient
    from accounts.models import Branch, User
    a = Branch.objects.create(name="A")
    c = APIClient()
    c.force_authenticate(User.objects.create_user("ma", password="secret-pass-1", role="manager", branch=a))
    assert c.patch("/api/settings/", {"meter_required": True}, format="json").status_code == 403
    assert c.get("/api/settings/").data[0]["meter_required"] is False
