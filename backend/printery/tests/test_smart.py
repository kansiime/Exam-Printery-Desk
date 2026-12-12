"""Smart checks: risk scores, unusual entries (with alerts) and debt prediction."""
from datetime import timedelta

import pytest
from django.utils import timezone

from printery.models import DebtNote, Notification, School, SmartFlag, Visit
from printery.reminders import run_reminders
from printery.tests.test_flow import full_flow, post, sell
from printery.tests.test_team_and_notifications import api, team  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db
TODAY = lambda: timezone.localdate()  # noqa: E731


def smart(api):
    r = api["owner"].get("/api/smart/")
    assert r.status_code == 200, r.data
    return r.data


def test_only_owner_sees_it_and_empty_is_fine(api, team):
    assert api["sales"].get("/api/smart/").status_code == 403
    d = smart(api)
    assert d["unusual"] == [] and d["debts"] == [] and d["totals"]["high_risk"] == 0
    assert {r["name"] for r in d["risk"]} >= {"Musa", "Sam", "Peter"} and all(r["score"] == 0 for r in d["risk"])


def test_more_copies_than_candidates_is_flagged_alerted_and_can_be_dismissed(api, team, django_capture_on_commit_callbacks):
    exam = full_flow(api, team)
    assert sell(api, exam, **{"new_school.candidates": 10, "date": TODAY().isoformat()}).status_code == 201
    u = [x for x in smart(api)["unusual"] if x["key"].startswith("visit-cand-")]
    assert u and u[0]["level"] == "bad" and "30 copies" in u[0]["text"] and u[0]["times"] == 3.0
    with django_capture_on_commit_callbacks(execute=True):
        run_reminders()
        run_reminders()
    alerts = Notification.objects.filter(recipient=team["owner"], title__startswith="Unusual: St Mary's SS bought 30")
    assert alerts.count() == 1 and alerts.get().link == "/owner/smart"
    assert api["owner"].post("/api/smart/dismiss/", {"key": u[0]["key"]}, format="json").status_code == 200
    assert SmartFlag.objects.filter(key=u[0]["key"]).exists()
    assert not [x for x in smart(api)["unusual"] if x["key"] == u[0]["key"]]
    assert api["sales"].post("/api/smart/dismiss/", {"key": "x"}, format="json").status_code == 403


def test_late_entry_and_old_cash_raise_risk(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, date=(TODAY() - timedelta(days=6)).isoformat()).status_code == 201  # 40,000 cash, never handed in
    d = smart(api)
    assert any(x["key"].startswith("visit-late-") and "entered 6 days later" in x["text"] for x in d["unusual"])
    musa = next(r for r in d["risk"] if r["name"] == "Musa")
    texts = " ".join(x["text"] for x in musa["reasons"])
    assert "Holding UGX 40,000 cash, the oldest collected 6 days ago" in texts and "entered 3 or more days after" in texts
    assert musa["score"] == sum(x["points"] for x in musa["reasons"]) and musa["score"] == 20 and musa["level"] == "low"
    assert musa["last_week"] == 0  # the sale wasn't there a week ago


def test_debt_prediction_drops_when_promise_broken(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, date=TODAY().isoformat(), paid=0, method="unpaid").status_code == 201
    first = smart(api)["debts"][0]
    assert first["school"] == "St Mary's SS" and first["owes"] == 60000 and first["chance"] >= 65 and first["level"] == "good"
    school = School.objects.get()
    DebtNote.objects.create(school=school, text="Will pay", promised_amount=60000, promised_date=TODAY() - timedelta(days=5),
                            created_by=team["sales"])
    Visit.objects.update(date=TODAY() - timedelta(days=50))
    d = smart(api)
    row = d["debts"][0]
    assert row["chance"] < first["chance"] and row["level"] == "bad" and row["action"] == "Owner to call or visit"
    assert "Broke 1 payment promise" in row["why"] and d["totals"]["doubtful"] == 60000
