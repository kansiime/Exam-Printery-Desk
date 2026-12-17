"""A store count that doesn't match the printer's: count again; still different, the owner decides."""
import pytest

from accounts.models import User
from printery.models import StoreReceipt
from printery.tests.test_flow import api, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def printed(api, qty=100):
    e = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": qty, "price": 1000})
    run = post(api["printer"], "/api/prints/", {"exam": e["id"]}, fmt="multipart")
    assert api["printer"].post(f"/api/prints/{run['id']}/finish/", {"qty": qty}, format="multipart").status_code == 200
    return e["id"]


def count(api, exam, qty):
    return api["store"].post("/api/receipts/", {"exam": exam, "qty": qty}, format="json")


def test_a_matching_count_is_saved_straight_away(api):
    e = printed(api)
    r = count(api, e, 100)
    assert r.status_code == 201 and r.data["matched"] is True and r.data["disputed"] is False


def test_first_wrong_count_is_not_saved_and_gives_no_number(api):
    e = printed(api)
    r = count(api, e, 97)
    assert r.status_code == 400 and r.data["matched"] is False
    assert "100" not in str(r.data)  # blind: the printer's figure is never shown
    assert not StoreReceipt.objects.filter(exam_id=e).exists()
    s = api["store"].get("/api/summary/store/").data
    row = next(x for x in s["exams"] if x["id"] == e)
    assert row["to_count"] and row["count_again"]
    # The recount matches: saved normally.
    assert count(api, e, 100).data["matched"] is True


def test_second_wrong_count_is_disputed_blocks_issuing_until_the_owner_decides(api):
    e = printed(api)
    count(api, e, 97)
    r = count(api, e, 98)
    assert r.status_code == 201 and r.data["disputed"] is True and "printed_qty" not in r.data
    sales = User.objects.get(username="musa")
    blocked = api["store"].post("/api/issues/", {"exam": e, "sales": sales.id, "qty": 10}, format="json")
    assert blocked.status_code == 400 and "decide" in str(blocked.data)
    # The owner sees both numbers and decides.
    lst = api["owner"].get("/api/receipts/?disputed=1").data
    lst = lst["results"] if isinstance(lst, dict) else lst
    assert lst[0]["printed_qty"] == 100 and lst[0]["qty"] == 98
    assert api["store"].post(f"/api/receipts/{r.data['id']}/resolve/", {"qty": 98}, format="json").status_code == 403
    ok = api["owner"].post(f"/api/receipts/{r.data['id']}/resolve/", {"qty": 98, "note": "Recounted with the manager"}, format="json")
    assert ok.status_code == 200 and ok.data["disputed"] is False and "store's count" in ok.data["resolution"]
    assert api["store"].post("/api/issues/", {"exam": e, "sales": sales.id, "qty": 10}, format="json").status_code == 201
    # Decided by the owner: no longer a warning.
    findings = str(api["owner"].get("/api/summary/audit/").data)
    assert "count disputed" not in findings and "store counted 98" not in findings
