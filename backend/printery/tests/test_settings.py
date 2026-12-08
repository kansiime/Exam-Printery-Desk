"""Settings: each branch's prices per copy; orders only say how many copies."""
import pytest

from accounts.models import Branch, User
from printery.models import Exam, ExamSeries
from printery.tests.test_branches import PW, branch_team
from printery.tests.test_flow import client_for, post

pytestmark = pytest.mark.django_db
PRICES = {"bot_lower": 1000, "bot_upper": 1500, "mot_lower": 1200, "mot_upper": 1700, "eot_lower": 1300, "eot_upper": 1800, "oth_lower": 800, "oth_upper": 1000, "other_price": 2000}


@pytest.fixture
def two():
    admin = User.objects.create_user("boss", password=PW, role="owner", first_name="Boss")
    a, b = Branch.objects.create(name="Kampala"), Branch.objects.create(name="Mbarara")
    ta, aa = branch_team(a, "a")
    tb, ab = branch_team(b, "b")
    return {"a": a, "b": b, "aa": aa, "ab": ab, "admin": client_for(admin)}


def order(c, kind="BOT", **over):
    return c.post("/api/series/", {"kind": kind, "term": 1, "year": 2027, "numbered": False,
                                   "lines": [{"level": "P2", "qty": 100}, {"level": "P7", "qty": 200}], **over}, format="json")


def test_orders_take_the_prices_from_settings(two):
    aa = two["aa"]
    res = order(aa["owner"])
    assert res.status_code == 400 and "Set the BOT prices per copy in Settings first" in str(res.data)
    assert aa["owner"].post("/api/exams/", {"name": "S.4 Mock", "ordered_qty": 50}, format="json").status_code == 400

    r = aa["owner"].patch("/api/settings/", PRICES, format="json")
    assert r.status_code == 200 and r.data["missing"] == [] and r.data["branch_name"] == "Kampala"
    sid = order(aa["owner"], "MOT").data["id"]
    s = ExamSeries.objects.get(pk=sid)
    assert (s.lower_price, s.upper_price) == (1200, 1700)
    assert {e.level: e.price for e in Exam.objects.filter(series=s)} == {"P2": 1200, "P7": 1700}
    e = post(aa["owner"], "/api/exams/", {"name": "S.4 Mock", "ordered_qty": 50})
    assert e["price"] == 2000
    # Prices still given on the order win (e.g. a special round).
    assert order(aa["owner"], "EOT", lower_price=900, upper_price=1400).status_code == 201
    assert ExamSeries.objects.get(kind="EOT").lower_price == 900


def test_each_branch_has_its_own_and_who_may_change_them(two):
    aa, ab, admin = two["aa"], two["ab"], two["admin"]
    aa["owner"].patch("/api/settings/", {"bot_lower": 1000}, format="json")
    ab["owner"].patch("/api/settings/", {"bot_lower": 800}, format="json")
    assert [x["bot_lower"] for x in aa["owner"].get("/api/settings/").data] == [1000]
    assert [(x["branch_name"], x["bot_lower"]) for x in admin.get("/api/settings/").data] == [("Kampala", 1000), ("Mbarara", 800)]
    # A manager can't change another branch; the super admin can, while looking at all branches.
    assert aa["owner"].patch("/api/settings/", {"branch": two["b"].id, "bot_lower": 5}, format="json").status_code == 400
    assert admin.patch("/api/settings/", {"branch": two["b"].id, "bot_lower": 850}, format="json").data["bot_lower"] == 850
    assert aa["owner"].patch("/api/settings/", {"bot_upper": -3}, format="json").status_code == 400
    assert aa["sales"].get("/api/settings/").status_code == 403
    assert aa["printer"].patch("/api/settings/", {"bot_lower": 1}, format="json").status_code == 403


def test_other_exams_by_class_during_the_term(two):
    from printery.tests.test_flow import photo
    aa = two["aa"]
    aa["owner"].patch("/api/settings/", {**PRICES, "oth_lower": 800, "oth_upper": 1000}, format="json")
    lines = [{"level": "P7", "qty": 250}, {"level": "P6", "qty": 180}]
    res = aa["owner"].post("/api/series/", {"kind": "OTH", "term": 3, "year": 2026, "lines": lines}, format="json")
    assert res.status_code == 400 and "Give the exam a name" in str(res.data)
    sid = post(aa["owner"], "/api/series/", {"kind": "OTH", "name": " Mock  1 ", "term": 3, "year": 2026, "lines": lines})["id"]
    assert {e.name: e.price for e in Exam.objects.filter(series_id=sid)} == {"Mock 1 Term 3 2026 · P.6": 1000, "Mock 1 Term 3 2026 · P.7": 1000}
    # Another one in the same term is fine; the same name again isn't.
    assert post(aa["owner"], "/api/series/", {"kind": "OTH", "name": "Weekly test 3", "term": 3, "year": 2026, "lines": lines[:1]})
    again = aa["owner"].post("/api/series/", {"kind": "OTH", "name": "mock 1", "term": 3, "year": 2026, "lines": lines}, format="json")
    assert again.status_code == 400 and "already exists" in str(again.data)
    # It counts in Printed per term, class by class, under "Other exams".
    p7 = Exam.objects.get(series_id=sid, level="P7")
    run = post(aa["printer"], "/api/prints/", {"exam": p7.id, "meter_before": 10, "photo_before": photo()}, fmt="multipart")
    post(aa["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 250, "spoilt": 0, "meter_after": 10 + 250 * 8, "photo_after": photo()}, fmt="multipart")
    r = aa["owner"].get("/api/printed/?year=2026&term=3").data
    row = next(c for c in r["by_class"] if c["level"] == "P7")
    assert row["OTH"] == 250 and r["totals"]["term_exams"]["copies"] == 250
