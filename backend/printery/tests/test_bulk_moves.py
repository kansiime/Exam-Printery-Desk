"""The stock table issues or takes back several classes at once, all or nothing."""
import pytest

from printery.models import Issue, Return
from printery.tests.test_flow import api, full_flow, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def make_exam(api, team, name):
    e = post(api["owner"], "/api/exams/", {"name": name, "ordered_qty": 50, "price": 1500, "pages": 4, "sides": 1, "numbered": False})
    run = post(api["printer"], "/api/prints/", {"exam": e["id"]})
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 50, "spoilt": 0})
    post(api["store"], "/api/receipts/", {"exam": e["id"], "qty": 50})
    return e


def test_bulk_issue_and_return(api, team):
    a, b = make_exam(api, team, "EOT · P.7"), make_exam(api, team, "EOT · P.6")
    made = post(api["owner"], "/api/issues/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 20}, {"exam": b["id"], "qty": 0}, {"exam": b["id"], "qty": 30}]})
    assert len(made) == 2 and Issue.objects.count() == 2
    bad = api["store"].post("/api/issues/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 5}, {"exam": b["id"], "qty": 999}]}, format="json")
    assert bad.status_code == 400 and "20" in bad.data["detail"] and Issue.objects.count() == 2  # nothing saved
    for x in Issue.objects.all():
        post(api["store"], f"/api/issues/{x.id}/handover/", {})
        post(api["sales"], f"/api/issues/{x.id}/accept/", {"counted": x.qty})
    back = post(api["store"], "/api/returns/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 4}, {"exam": b["id"], "qty": 6}]})
    assert len(back) == 2 and Return.objects.count() == 2
    assert api["store"].post("/api/returns/bulk/", {"sales": team["sales"].id, "rows": []}, format="json").status_code == 400
