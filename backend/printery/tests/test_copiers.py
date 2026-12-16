"""Several printers: each picks a copier from the branch's list, and a copier runs one job at a time."""
import pytest
from rest_framework.test import APIClient

from accounts.models import User
from printery.tests.test_flow import api, photo, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def john():
    c = APIClient()
    c.force_authenticate(User.objects.create_user("john", password="secret-pass-1", role="printer", first_name="John"))
    return c


def exam(api, name):
    return post(api["owner"], "/api/exams/", {"name": name, "ordered_qty": 100, "price": 2000, "sides": 1})["id"]


def start(c, exam_id, machine, before=1000):
    return c.post("/api/prints/", {"exam": exam_id, "machine": machine, "meter_before": before, "photo_before": photo()}, format="multipart")


def test_the_manager_lists_the_copiers(api):
    assert api["owner"].get("/api/settings/").data[0]["copiers"] == ["Main copier"]
    r = api["owner"].patch("/api/settings/", {"copiers": ["Main copier", " Copier  2 ", "copier 2", ""]}, format="json")
    assert r.data["copiers"] == ["Main copier", "Copier 2"]
    assert api["owner"].patch("/api/settings/", {"copiers": []}, format="json").status_code == 400
    assert [c["name"] for c in api["printer"].get("/api/copiers/").data] == ["Main copier", "Copier 2"]


def test_a_copier_not_on_the_list_is_refused(api):
    r = start(api["printer"], exam(api, "P.7 Maths"), "main copier 1")
    assert r.status_code == 400 and "Pick a copier" in str(r.data)
    r = start(api["printer"], exam(api, "P.6 Maths"), "  MAIN copier ")
    assert r.status_code == 201 and r.data["machine"] == "Main copier"


def test_two_printers_cannot_use_one_copier_at_once(api, john):
    api["owner"].patch("/api/settings/", {"copiers": ["Main copier", "Copier 2"]}, format="json")
    a, b = exam(api, "P.7 Maths"), exam(api, "P.6 Maths")
    run = start(api["printer"], a, "Main copier").data
    busy = {c["name"]: c["busy"] for c in john.get("/api/copiers/").data}
    assert busy["Main copier"]["by"] == "Peter" and busy["Copier 2"] is None
    r = start(john, b, "Main copier", 5000)
    assert r.status_code == 400 and "Main copier is busy: Peter is printing P.7 Maths" in str(r.data)
    r = john.post("/api/other-prints/", {"description": "Letters", "machine": "Main copier", "meter_before": 1, "meter_after": 5,
                                         "photo_before": photo(), "photo_after": photo()}, format="multipart")
    assert r.status_code == 400 and "busy" in str(r.data)
    assert start(john, b, "Copier 2", 5000).status_code == 201  # another copier is fine
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 100, "spoilt": 0, "meter_after": 1800, "photo_after": photo()}, fmt="multipart")
    assert john.post("/api/other-prints/", {"description": "Letters", "machine": "Main copier", "meter_before": 1800, "meter_after": 1805,
                                            "photo_before": photo(), "photo_after": photo()}, format="multipart").status_code == 201


def test_no_copier_chosen_goes_on_the_branch_copier_and_jobs_may_overlap(api, team):
    from printery.tests.test_flow import photo, post
    a = post(api["owner"], "/api/exams/", {"name": "Mock A", "ordered_qty": 10, "price": 1000})
    b = post(api["owner"], "/api/exams/", {"name": "Mock B", "ordered_qty": 10, "price": 1000})
    r1 = post(api["printer"], "/api/prints/", {"exam": a["id"], "meter_before": 10, "photo_before": photo()}, fmt="multipart")
    r2 = post(api["printer"], "/api/prints/", {"exam": b["id"], "meter_before": 10, "photo_before": photo()}, fmt="multipart")
    assert r1["machine"] == r2["machine"] == "Main copier"
    o = post(api["printer"], "/api/other-prints/", {"description": "Receipts", "meter_before": 1, "meter_after": 5,
                                                    "photo_before": photo(), "photo_after": photo()}, fmt="multipart")
    assert o["machine"] == "Main copier"
