"""Returns are counted twice, blind: by the store keeper and by the sales person. A mismatch is counted again;
still different, the owner or a manager decides."""
import pytest

from printery.tests.test_flow import api, full_flow, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def give_back(api, team, qty=10):
    exam = full_flow(api, team)  # Musa accepted 40 copies (serials 1-40)
    r = post(api["store"], "/api/returns/", {"exam": exam["id"], "sales": team["sales"].id, "qty": qty, "serials": f"31-{30 + qty}"})
    return exam, r


def field(api):
    return api["sales"].get("/api/summary/field/").data


def test_matching_counts_accept_the_return(api, team):
    exam, r = give_back(api, team)
    s = field(api)
    assert s["holding"] == 30  # handed back: no longer Musa's to sell
    assert [x["id"] for x in s["pending_returns"]] == [r["id"]] and "qty" not in s["pending_returns"][0]  # blind
    store = next(e for e in api["store"].get("/api/summary/store/").data["exams"] if e["id"] == exam["id"])
    assert store["returned"] == 0  # not in the store until the counts agree
    ok = post(api["sales"], f"/api/returns/{r['id']}/confirm/", {"counted": 10})
    assert ok["accepted_at"]
    store = next(e for e in api["store"].get("/api/summary/store/").data["exams"] if e["id"] == exam["id"])
    assert store["returned"] == 10 and field(api)["pending_returns"] == []


def test_mismatch_counts_again_then_the_owner_decides(api, team):
    exam, r = give_back(api, team)
    first = api["sales"].post(f"/api/returns/{r['id']}/confirm/", {"counted": 8}, format="json")
    assert first.status_code == 400 and first.data["matched"] is False and "10" not in str(first.data)
    second = post(api["sales"], f"/api/returns/{r['id']}/confirm/", {"counted": 8})
    assert second["disputed"] is True and not second["accepted_at"]
    assert api["store"].get("/api/returns/").data[0].get("sales_count") is None  # the store never sees Musa's number
    assert any("return disputed" in f["text"] if isinstance(f, dict) else "return disputed" in f
               for f in api["owner"].get("/api/summary/audit/").data["findings"])
    assert api["store"].post(f"/api/returns/{r['id']}/resolve/", {"qty": 8}, format="json").status_code == 403
    assert api["owner"].post(f"/api/returns/{r['id']}/resolve/", {"qty": 99}, format="json").status_code == 400
    done = post(api["owner"], f"/api/returns/{r['id']}/resolve/", {"qty": 8, "note": "Counted together"})
    assert done["accepted_at"] and "sales person's count" in done["resolution"]
    assert field(api)["holding"] == 32
    store = next(e for e in api["store"].get("/api/summary/store/").data["exams"] if e["id"] == exam["id"])
    assert store["returned"] == 8
