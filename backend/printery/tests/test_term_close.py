"""Close of term: a term exam closes only when every copy and every shilling is accounted for."""
import io

import pytest
from openpyxl import load_workbook

from printery.models import Exam, ExamSeries, Notification
from printery.tests.test_flow import photo, post
from printery.tests.test_team_and_notifications import api, team  # noqa: F401

pytestmark = pytest.mark.django_db


def small_bot(api):
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 100, "pages": 4}]})["id"]
    return sid, Exam.objects.get(series_id=sid)


def print_and_count(api, exam, printed=100, counted=100):
    run = post(api["printer"], "/api/prints/", {"exam": exam.id, "meter_before": 1000, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": printed, "spoilt": 0, "meter_after": 1000 + printed * 4,
                                                             "photo_after": photo()}, fmt="multipart")
    if counted == printed:
        post(api["store"], "/api/receipts/", {"exam": exam.id, "qty": counted})
        return
    # Counted twice and still different: the owner decides (here: the store's count is right).
    post(api["store"], "/api/receipts/", {"exam": exam.id, "qty": counted}, ok=(400,))
    r = post(api["store"], "/api/receipts/", {"exam": exam.id, "qty": counted})
    post(api["owner"], f"/api/receipts/{r['id']}/resolve/", {"qty": counted})


def whats(check):
    return [b["what"] for b in check["blockers"]]


def test_a_term_exam_closes_only_when_everything_is_accounted_for(api, team, django_capture_on_commit_callbacks):
    sid, p7 = small_bot(api)
    url = f"/api/series/{sid}/close/"
    check = api["owner"].get(url).data
    assert check["state"] == "open" and "P.7 (order 1): never printed" in whats(check)
    # Closing must be started first, so the store does its final count.
    assert api["owner"].post(url, {"action": "close"}, format="json").status_code == 400

    print_and_count(api, p7, printed=100, counted=98)  # 2 copies lost between printer and store
    issue = post(api["store"], "/api/issues/", {"exam": p7.id, "sales": team["sales"].id, "qty": 50})
    with django_capture_on_commit_callbacks(execute=True):
        check = post(api["owner"], url, {"action": "start"})
    assert check["state"] == "closing"
    assert "Final count for BOT Term 1 2027" in [n.title for n in Notification.objects.filter(recipient=team["store"])]
    assert "BOT Term 1 2027 is closing" in [n.title for n in Notification.objects.filter(recipient=team["sales"])]
    assert any("Musa hasn't counted copies" in w for w in whats(check))
    assert any("final count of copies left in the store not done" in w for w in whats(check))

    post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 50})
    r = api["sales"].post("/api/visits/", {"client_id": "6f1c1b8e-0000-4000-8000-0000000000a1", "exam": p7.id, "new_school.name": "Hill Primary",
                                           "date": "2027-02-10", "copies": 30, "paid": 30000, "method": "cash", "note_no": "1",
                                           "note_photo": photo("n.jpg")}, format="multipart")
    assert r.status_code == 201, r.data
    check = api["owner"].get(url).data
    assert "P.7 (order 1): Musa still holds 20 copies" in whats(check)
    assert "Musa still holds UGX 30,000 in cash" in whats(check)

    # While closing, the store keeper can't see what should be left: they count blind.
    row = next(e for e in api["store"].get("/api/summary/store/").data["exams"] if e["id"] == p7.id)
    assert row["in_store"] is None and row["issued"] is None and row["final_count"] is True
    assert next(e for e in api["owner"].get("/api/summary/store/").data["exams"] if e["id"] == p7.id)["in_store"] == 48
    left = api["store"].get("/api/leftover-counts/").data
    assert left[0]["exams"][0]["state"] == "to_count" and "expected" not in str(left)
    with django_capture_on_commit_callbacks(execute=True):
        r = api["store"].post("/api/leftover-counts/", {"exam": p7.id, "counted": 45}, format="json")
    assert r.data["matched"] is False
    assert Notification.objects.filter(recipient=team["owner"], title__startswith="Final count doesn't match").exists()

    # Musa returns his copies, so the store's count is out of date and must be done again.
    ret = post(api["store"], "/api/returns/", {"exam": p7.id, "sales": team["sales"].id, "qty": 20})
    post(api["sales"], f"/api/returns/{ret['id']}/confirm/", {"counted": 20})  # Musa's own count matches
    check = api["owner"].get(url).data
    assert any("after the final count" in w for w in whats(check))
    assert api["store"].post("/api/leftover-counts/", {"exam": p7.id, "counted": 67}, format="json").data["matched"] is False

    # Cash: sales person -> store keeper -> manager, confirmed.
    post(api["store"], "/api/cash/", {"sales": team["sales"].id, "amount": 30000})
    h = post(api["store"], "/api/handovers/", {"amount": 30000})
    check = api["owner"].get(url).data
    assert any("not confirmed" in w for w in whats(check))
    post(api["owner"], f"/api/handovers/{h['id']}/confirm/", {})

    check = api["owner"].get(url).data
    assert check["blockers"] == [], check["blockers"]
    assert {g["copies"] for g in check["gaps"]} == {2, 1}  # 2 lost before the store, 1 missing from the store
    assert check["copies"]["sold"] == 30 and check["copies"]["leftover_counted"] == 67
    # Gaps must be accepted with a reason; they are named against the people involved.
    assert api["owner"].post(url, {"action": "close"}, format="json").status_code == 400
    with django_capture_on_commit_callbacks(execute=True):
        r = api["owner"].post(url, {"action": "close", "accept_gaps": True, "note": "Two copies spoilt in folding, one lost."}, format="json")
    assert r.status_code == 200, r.data
    s = ExamSeries.objects.get(pk=sid)
    assert s.closed_at and Exam.objects.get(pk=p7.id).closed_at
    assert any("Peter" in g["detail"] and "Sam" in g["detail"] for g in s.close_report["gaps"])
    # Closed: locked, no extra orders, but schools can still pay debts.
    assert api["store"].post("/api/issues/", {"exam": p7.id, "sales": team["sales"].id, "qty": 1}, format="json").status_code == 400
    assert api["owner"].post(f"/api/series/{sid}/order/", {"lines": [{"level": "P7", "qty": 5, "pages": 4}]}, format="json").status_code == 400
    assert api["owner"].get(url).data["state"] == "closed"

    res = api["owner"].get(f"/api/series/{sid}/excel/")
    wb = load_workbook(io.BytesIO(res.content))
    rows = [r for r in wb["Term close"].iter_rows(values_only=True)]
    assert rows[0][0].startswith("Closed on") and "Two copies spoilt" in rows[0][0]
    head = rows[2]
    p7_row = rows[3]
    assert p7_row[head.index("Lost between printer and store")] == 2 and p7_row[head.index("Missing from store")] == 1
    checklist = [r for r in wb["Close checklist"].iter_rows(values_only=True)]
    assert any(r[0] == "Copies not accounted for (accepted)" for r in checklist)

    # Reopening needs a reason and unlocks it.
    assert api["owner"].post(url, {"action": "reopen"}, format="json").status_code == 400
    assert api["owner"].post(url, {"action": "reopen", "note": "A school returned 5 unused copies."}, format="json").status_code == 200
    assert not Exam.objects.get(pk=p7.id).closed_at and "Reopened by" in ExamSeries.objects.get(pk=sid).close_note


def test_a_clean_term_exam_closes_without_a_note(api, team):
    sid, p7 = small_bot(api)
    print_and_count(api, p7)
    post(api["owner"], f"/api/series/{sid}/close/", {"action": "start"})
    assert api["store"].post("/api/leftover-counts/", {"exam": p7.id, "counted": 100}, format="json").data["matched"] is True
    r = api["owner"].post(f"/api/series/{sid}/close/", {"action": "close"}, format="json")
    assert r.status_code == 200 and r.data["gaps"] == []
    # Only the store keeper does the final count.
    assert api["sales"].get("/api/leftover-counts/").status_code == 403
    assert api["sales"].get(f"/api/series/{sid}/close/").status_code == 403


def test_a_stuck_closing_is_reminded_daily(api, team, django_capture_on_commit_callbacks):
    from datetime import timedelta

    from django.utils import timezone

    from printery.reminders import run_reminders
    sid, p7 = small_bot(api)
    print_and_count(api, p7)
    post(api["owner"], f"/api/series/{sid}/close/", {"action": "start"})
    with django_capture_on_commit_callbacks(execute=True):
        run_reminders(timezone.now() + timedelta(days=2))
    n = Notification.objects.get(recipient=team["owner"], title="BOT Term 1 2027 is still not closed")
    assert "final count" in n.body and "Sam" in n.body
    assert Notification.objects.filter(recipient=team["store"], title="Final count for BOT Term 1 2027 is not finished").exists()
