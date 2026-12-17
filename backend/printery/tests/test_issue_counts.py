"""Copies given to a sales person: the store keeper, the owner or a manager issues them; the sales person counts
them blind at the store. A mismatch is counted again; still different, the owner or a manager decides."""
import pytest

from printery.models import Notification
from printery.tests.test_flow import api, full_flow, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def field(api):
    return api["sales"].get("/api/summary/field/").data


def in_store(api, exam):
    return next(e for e in api["store"].get("/api/summary/store/").data["exams"] if e["id"] == exam["id"])["in_store"]


def test_owner_distributes_and_the_store_keeper_is_told(api, team, django_capture_on_commit_callbacks):
    exam = full_flow(api, team)  # 98 counted, 40 accepted by Musa
    with django_capture_on_commit_callbacks(execute=True):
        issue = post(api["owner"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 10, "serials": "41-50"})
    assert in_store(api, exam) == 48
    note = Notification.objects.get(recipient=team["store"], title__startswith="Hand over")
    assert "10 copies" in note.body
    musa = Notification.objects.filter(recipient=team["sales"], title__contains="gave you copies").latest("id")
    assert "Collect them from the store" in musa.body and "10" not in musa.body  # blind
    pending = field(api)["pending_issues"]
    assert pending[0]["qty"] is None and pending[0]["by_role"] == "owner" and pending[0]["handed_at"] is None
    # Musa can't count before the store keeper hands them over.
    early = api["sales"].post(f"/api/issues/{issue['id']}/accept/", {"counted": 10}, format="json")
    assert early.status_code == 400 and "handed" in early.data["counted"]
    assert api["sales"].post(f"/api/issues/{issue['id']}/handover/", {}, format="json").status_code == 403
    with django_capture_on_commit_callbacks(execute=True):
        h = post(api["store"], f"/api/issues/{issue['id']}/handover/", {})
    assert h["handed_at"] and h["handed_by_name"]
    assert Notification.objects.filter(recipient=team["sales"], title__contains="handed you copies").exists()
    ok = post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 10})
    assert ok["accepted_at"] and field(api)["holding"] == 50


def test_mismatch_counts_again_then_the_owner_decides(api, team):
    exam = full_flow(api, team)
    issue = post(api["owner"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 10, "serials": "41-50"})
    post(api["store"], f"/api/issues/{issue['id']}/handover/", {})
    first = api["sales"].post(f"/api/issues/{issue['id']}/accept/", {"counted": 9}, format="json")
    assert first.status_code == 400 and first.data["matched"] is False and "10" not in str(first.data)
    second = post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 9})
    assert second["disputed"] is True and not second["accepted_at"]
    # A third try does nothing: it waits for the owner.
    again = post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 10})
    assert again["disputed"] is True and not again["accepted_at"]
    assert [x["id"] for x in api["owner"].get("/api/issues/?disputed=1").data] == [issue["id"]]
    assert api["store"].post(f"/api/issues/{issue['id']}/resolve/", {"qty": 9}, format="json").status_code == 403
    assert api["owner"].post(f"/api/issues/{issue['id']}/resolve/", {"qty": 999}, format="json").status_code == 400
    done = post(api["owner"], f"/api/issues/{issue['id']}/resolve/", {"qty": 9, "note": "One was spoilt"})
    assert done["accepted_at"] and "sales person's count" in done["resolution"]
    assert field(api)["holding"] == 49 and in_store(api, exam) == 49  # the extra copy stays in the store


def test_store_keeper_issues_are_handed_over_at_once(api, team):
    exam = full_flow(api, team)
    issue = post(api["store"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 5, "serials": "41-45"})
    assert issue["handed_at"]
    assert post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 5})["accepted_at"]
