"""Term exams (BOT, MOT, EOT): an order for every class, extra orders, price bands, and the Excel files."""
import io

import pytest
from openpyxl import load_workbook

from accounts.models import Branch, User
from printery.models import Exam, Notification
from printery.tests.test_flow import client_for, photo, post
from printery.tests.test_team_and_notifications import api, team  # noqa: F401

pytestmark = pytest.mark.django_db
CLASSES = ["B", "M", "T", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]


def bot(api, **over):
    data = {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500, "sides": 1, "numbered": False,
            "lines": [{"level": lv, "qty": 1000, "pages": 4 if lv in ("B", "M", "T") else 8} for lv in CLASSES]}
    data.update(over)
    return api["owner"].post("/api/series/", data, format="json")


def test_a_term_exam_orders_every_class_at_its_band_price(api, team, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        r = bot(api)
    assert r.status_code == 201, r.data
    exams = list(Exam.objects.filter(series_id=r.data["id"]).order_by("id"))
    assert [e.name for e in exams][:4] == ["BOT Term 1 2027 · Baby class", "BOT Term 1 2027 · Middle class",
                                           "BOT Term 1 2027 · Top class", "BOT Term 1 2027 · P.1"]
    assert {e.level: e.price for e in exams} == {**{lv: 1000 for lv in CLASSES[:6]}, **{lv: 1500 for lv in CLASSES[6:]}}
    assert all(e.ordered_qty == 1000 and e.order_no == 1 for e in exams)
    n = Notification.objects.get(recipient=team["printer"], title="New print order: BOT Term 1 2027")
    assert "10,000 copies for 10 class(es)" in n.body
    # The same round can't be made twice; extra copies are an extra order.
    assert bot(api).status_code == 400


def test_extra_orders_and_price_changes(api):
    sid = bot(api).data["id"]
    r = api["owner"].post(f"/api/series/{sid}/order/", {"lines": [{"level": "P3", "qty": 200, "pages": 8}, {"level": "P7", "qty": 50, "pages": 10},
                                                                 {"level": "B", "qty": 0, "pages": 4}]}, format="json")
    assert r.status_code == 201 and r.data["order_no"] == 2
    assert sorted(Exam.objects.filter(series_id=sid, order_no=2).values_list("name", flat=True)) == [
        "BOT Term 1 2027 · P.3 (order 2)", "BOT Term 1 2027 · P.7 (order 2)"]
    d = api["owner"].get(f"/api/series/{sid}/").data
    p3 = next(c for c in d["classes"] if c["level"] == "P3")
    assert p3["ordered"] == 1200 and p3["orders"] == 2 and len(d["orders"]) == 2
    assert {b["band"]: b["ordered"] for b in d["bands"]} == {"Baby class to P.3": 6200, "P.4 to P.7": 4050}
    assert api["owner"].post(f"/api/series/{sid}/order/", {"lines": [{"level": "P3", "qty": 0, "pages": 8}]}, format="json").status_code == 400
    # New prices reach the round's open orders.
    api["owner"].patch(f"/api/series/{sid}/", {"upper_price": 1800}, format="json")
    assert set(Exam.objects.filter(series_id=sid, level="P7").values_list("price", flat=True)) == {1800}
    assert set(Exam.objects.filter(series_id=sid, level="P2").values_list("price", flat=True)) == {1000}
    # Only the owner (or a manager) manages term exams.
    assert api["sales"].get("/api/series/").status_code == 403


def test_excel_shows_papers_printed_by_class_order_school_and_seller(api, team):
    sid = bot(api).data["id"]
    p7 = Exam.objects.get(series_id=sid, level="P7")
    run = post(api["printer"], "/api/prints/", {"exam": p7.id, "meter_before": 5000, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 1000, "spoilt": 3, "meter_after": 5000 + 8003, "photo_after": photo()}, fmt="multipart")
    post(api["store"], "/api/receipts/", {"exam": p7.id, "qty": 1000})
    issue = post(api["store"], "/api/issues/", {"exam": p7.id, "sales": team["sales"].id, "qty": 100})
    post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": issue["qty"]})
    r = api["sales"].post("/api/visits/", {"client_id": "6f1c1b8e-0000-4000-8000-000000000001", "exam": p7.id, "new_school.name": "Hill Primary",
                                           "date": "2027-02-10", "copies": 60, "paid": 50000, "method": "cash", "note_no": "77",
                                           "note_photo": photo("n.jpg")}, format="multipart")
    assert r.status_code == 201, r.data
    d = api["owner"].get(f"/api/series/{sid}/").data
    c = next(c for c in d["classes"] if c["level"] == "P7")
    assert (c["printed"], c["pages_printed"], c["sheets"], c["sold"], c["value"], c["debt"]) == (1000, 8003, 8003, 60, 90000, 40000)

    res = api["owner"].get(f"/api/series/{sid}/excel/")
    assert res.status_code == 200 and "BOT-Term-1-2027.xlsx" in res["Content-Disposition"]
    wb = load_workbook(io.BytesIO(res.content))
    assert wb.sheetnames == ["Summary", "By class", "By price band", "By order", "Printing jobs", "Store", "Term close", "Close checklist", "Schools", "Sales people",
                             "Debts", "Copies with sales people", "Sales"]
    by_class = [r for r in wb["By class"].iter_rows(values_only=True)]
    head = by_class[0]
    p7_row = next(r for r in by_class if r[0] == "P.7")
    assert p7_row[head.index("Pages printed (meter)")] == 8003 and p7_row[head.index("Copies printed")] == 1000
    total = by_class[-1]
    assert total[0] == "Total" and total[head.index("Copies ordered")] == 10000 and total[head.index("Price (UGX)")] in ("", None)
    schools = [r for r in wb["Schools"].iter_rows(values_only=True)]
    assert any(r and r[0] == "Hill Primary" and 60 in r for r in schools)
    jobs = [r for r in wb["Printing jobs"].iter_rows(values_only=True)]
    assert jobs[1][2] == "P.7" and jobs[1][8] == 8003 and jobs[1][10] == 0  # no extra pages

    bot(api, kind="MOT")
    res = api["owner"].get("/api/series-excel/?year=2027")
    wb = load_workbook(io.BytesIO(res.content))
    assert "Copies printed" in wb.sheetnames and "Sheets of paper" in wb.sheetnames
    rows = [r for r in wb["Copies printed"].iter_rows(values_only=True) if r and r[0]]
    assert rows[0][0].startswith("Copies printed") and rows[1][0] == "Exam"  # a note, then the headings
    assert [r[0] for r in rows[2:]] == ["BOT Term 1 2027", "MOT Term 1 2027", "Total"]
    assert rows[2][-1] == 1000 and rows[3][-1] == 0


def test_term_exams_stay_in_their_branch(api, team):
    a, b = Branch.objects.create(name="A"), Branch.objects.create(name="B")
    ma = User.objects.create_user("ma", password="secret-pass-1", role="manager", branch=a)
    mb = User.objects.create_user("mb", password="secret-pass-1", role="manager", branch=b)
    r = client_for(ma).post("/api/series/", {"kind": "EOT", "term": 3, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "lines": [{"level": "P1", "qty": 10, "pages": 2}]}, format="json")
    assert r.status_code == 201
    assert client_for(mb).get("/api/series/").data == []
    assert client_for(mb).get(f"/api/series/{r.data['id']}/").status_code == 404
    # The other branch can run its own EOT Term 3 2027.
    assert client_for(mb).post("/api/series/", {"kind": "EOT", "term": 3, "year": 2027, "lower_price": 900, "upper_price": 1200,
                                                "lines": [{"level": "P1", "qty": 10, "pages": 2}]}, format="json").status_code == 201
    assert Exam.unscoped.get(series_id=r.data["id"]).branch == a
