"""Optional numbers by class (Baby to P.7) at each step, and the sheet of what was done."""
import json
import uuid

import pytest

from printery.tests.test_flow import api, photo, post, team  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def flow_with_classes(api, team, split=True):
    c = (lambda d: d) if split else (lambda d: {})
    exam = post(api["owner"], "/api/exams/", {"name": "P.6-P.7 Weekly test", "ordered_qty": 100, "price": 1000,
                                              "classes": c({"P6": 40, "P7": 60})})
    run = post(api["printer"], "/api/prints/", {"exam": exam["id"], "machine": "Main copier", "meter_before": 0, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 100, "spoilt": 0, "meter_after": 200, "photo_after": photo(),
                                                               "classes": json.dumps(c({"P6": 40, "P7": 60}))}, fmt="multipart")
    post(api["store"], "/api/receipts/", {"exam": exam["id"], "qty": 100, "classes": c({"P6": 40, "P7": 60})})
    issue = post(api["store"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 50, "classes": c({"P6": 20, "P7": 30})})
    post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 50})
    r = api["sales"].post("/api/visits/", {"client_id": str(uuid.uuid4()), "exam": exam["id"], "new_school.name": "Kisubi PS",
                                            "date": "2026-11-20", "copies": 25, "paid": 25000, "method": "cash", "note_no": "77",
                                            "note_photo": photo("n.jpg"), "classes": json.dumps(c({"P7": 25}))}, format="multipart")
    assert r.status_code == 201, r.data
    ret = post(api["store"], "/api/returns/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 5, "classes": c({"P6": 5})})
    post(api["sales"], f"/api/returns/{ret['id']}/confirm/", {"counted": 5})  # Musa's own count matches
    return exam


def test_classes_are_optional_and_must_add_up(api, team):
    plain = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 30, "price": 1000})
    assert plain["classes"] == {}
    r = api["owner"].post("/api/exams/", {"name": "Mock 2", "ordered_qty": 30, "price": 1000, "classes": {"P7": 20, "P6": 5}}, format="json")
    assert r.status_code == 400 and "add up to 25" in str(r.data["classes"])
    r = api["owner"].post("/api/exams/", {"name": "Mock 3", "ordered_qty": 30, "price": 1000, "classes": {"S4": 30}}, format="json")
    assert r.status_code == 400
    ok = post(api["owner"], "/api/exams/", {"name": "Mock 4", "ordered_qty": 30, "price": 1000, "classes": {"P7": 30, "P6": 0}})
    assert ok["classes"] == {"P7": 30}
    assert "classes" not in api["store"].get("/api/exams/").data[0]  # store counts stay blind


def test_sheet_shows_each_class_and_every_step(api, team):
    exam = flow_with_classes(api, team)
    assert api["sales"].get("/api/class-sheet/").status_code == 403
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    rows = {r["level"]: r for r in d["rows"]}
    assert set(rows) == {"P6", "P7"}
    assert (rows["P7"]["ordered"], rows["P7"]["printed"], rows["P7"]["counted"],
                                              rows["P7"]["issued"], rows["P7"]["sold"]) == (60, 60, 60, 30, 25)
    assert rows["P6"]["returned"] == 5 and rows["P6"]["in_store"] == 40 - 20 + 5 and rows["P6"]["with_sales"] == 15
    assert d["totals"]["sold"] == 25 and d["totals"]["in_store"] == 55
    assert [s["what"] for s in d["steps"]][:3] == ["Ordered", "Printed", "Counted in store"]
    assert any(s["what"] == "Sold to Kisubi PS" and s["classes"] == "P.7 25" for s in d["steps"])
    assert any(c["key"] == f"exam={exam['id']}" for c in d["choices"]["exams"])


def test_numbers_without_a_split_still_add_up(api, team):
    exam = flow_with_classes(api, team, split=False)
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    assert [r["label"] for r in d["rows"]] == ["Not split by class"]
    assert d["totals"]["ordered"] == 100 and d["totals"]["sold"] == 25


def test_term_exam_sheet_is_class_by_class(api, team):
    r = api["owner"].post("/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                            "lines": [{"level": "P1", "qty": 30}, {"level": "P7", "qty": 50}]}, format="json")
    assert r.status_code == 201, r.data
    d = api["owner"].get(f"/api/class-sheet/?series={r.data['id']}").data
    assert [(x["label"], x["ordered"]) for x in d["rows"]] == [("P.1", 30), ("P.7", 50)]
    assert d["steps"][0]["classes"] == "" and d["steps"][0]["exam"]


def test_sales_list_and_excel(api, team):
    exam = flow_with_classes(api, team)
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    assert len(d["sales"]) == 1
    sale = d["sales"][0]
    assert (sale["date"], sale["school"], sale["classes"], sale["copies"], sale["amount"], sale["owes"]) == \
        ("2026-11-20", "Kisubi PS", "P.7 25", 25, 25000, 0)
    assert d["sales_total"]["amount"] == 25000
    rows = {r["level"]: r for r in d["rows"]}
    assert rows["P7"]["value"] == 25000 and d["totals"]["value"] == 25000
    r = api["owner"].get(f"/api/class-sheet/excel/?exam={exam['id']}")
    assert r.status_code == 200 and r["Content-Disposition"].endswith('.xlsx"')
    from io import BytesIO
    from openpyxl import load_workbook
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["By class", "Sales", "By sales person", "Sales - Musa", "By school", "School - Kisubi PS",
                             "Class - P.6", "Class - P.7", "Step by step"]
    assert [c.value for c in wb["Sales - Musa"][3]][:2] == ["Date", "School"]
    assert any("Kisubi PS" in str(c.value) for row in wb["Sales"].iter_rows() for c in row)
    pdf = api["owner"].get(f"/api/class-sheet/excel/?exam={exam['id']}&file=pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert api["sales"].get(f"/api/class-sheet/excel/?exam={exam['id']}").status_code == 403


def test_each_sales_person_has_their_own_lines(api, team):
    exam = flow_with_classes(api, team)
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    assert d["by_seller"] == [{"name": "Musa", "issued": 50, "returned": 5, "sold": 25, "amount": 25000, "paid": 25000, "owes": 0,
                               "visits": 1, "holding": 20, "classes": "P.7 25"}]


def test_each_school_has_its_own_lines(api, team):
    exam = flow_with_classes(api, team)
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    assert d["by_school"] == [{"name": "Kisubi PS", "visits": 1, "copies": 25, "amount": 25000, "paid": 25000, "owes": 0,
                               "sellers": "Musa", "first": "2026-11-20", "last": "2026-11-20", "classes": "P.7 25"}]
    assert "_split" not in d["sales"][0]


def test_sheet_names_are_safe_and_unique():
    from printery.class_sheet import name_sheet
    used = {"Sales"}
    assert name_sheet("School - St. Mary's [Kisubi]/Day", used) == "School - St. Mary's  Kisubi  Da"
    a = name_sheet("School - A very long school name primary one", used)
    b = name_sheet("School - A very long school name primary two", used)
    assert len(a) <= 31 and len(b) <= 31 and a != b


def test_each_class_has_its_part_of_every_sale(api, team):
    exam = flow_with_classes(api, team)
    d = api["owner"].get(f"/api/class-sheet/?exam={exam['id']}").data
    assert d["class_sales"] == {"P7": [{"date": "2026-11-20", "school": "Kisubi PS", "sales": "Musa", "exam": "", "copies": 25,
                                        "price": 1000, "amount": 25000}]}


def test_sales_without_a_split_go_to_not_split(api, team):
    plain = flow_with_classes(api, team, split=False)
    d = api["owner"].get(f"/api/class-sheet/?exam={plain['id']}").data
    assert list(d["class_sales"]) == ["-"] and d["class_sales"]["-"][0]["copies"] == 25
