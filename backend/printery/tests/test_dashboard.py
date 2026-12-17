"""Everyone gets their own dashboard: this week's numbers, a 7-day chart, what waits for them and a streak."""
import pytest

from printery.tests.test_flow import api, photo, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def test_each_role_gets_a_dashboard(api):
    e = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 50, "price": 1000})
    run = post(api["printer"], "/api/prints/", {"exam": e["id"]}, fmt="multipart")
    assert api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": 50}, format="multipart").status_code == 200
    for role in ["owner", "printer", "store", "sales"]:
        r = api[role].get("/api/my-dashboard/")
        assert r.status_code == 200, (role, r.content[:300])
        d = r.data
        assert len(d["chart"]["points"]) == 7 and len(d["tiles"]) == 4 and d["role"] in (role, "manager")
    p = api["printer"].get("/api/my-dashboard/").data
    assert p["tiles"][0]["value"] == 50 and p["chart"]["week"] == 50 and p["streak"] == 1
    s = api["store"].get("/api/my-dashboard/").data
    assert s["tiles"][0]["value"] == 1  # one exam to count: how many jobs, never the quantity
    assert not any("50" in str(t) for t in s["todo"])


def test_signed_out_gets_nothing(client):
    assert client.get("/api/my-dashboard/").status_code in (401, 403)
