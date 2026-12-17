"""The day-by-day sheet: classes down, dates across, total, price and amount, for each person's own part."""
from io import BytesIO

import pytest
from django.core.cache import cache
from openpyxl import load_workbook

from printery.tests.test_flow import full_flow, sell
from printery.tests.test_team_and_notifications import api, team  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_throttle():
    cache.clear()


def test_sold_by_date(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=0, method="unpaid", serials="1-10", date="2026-11-18").status_code == 201
    assert sell(api, exam, copies=4, paid=0, method="unpaid", serials="11-14", note_no="0013", date="2026-11-20",
                **{"new_school.name": "Kisubi High"}).status_code == 201
    r = api["owner"].get("/api/reports/daily/?measure=sold&period=all").data
    assert r["dates"] == ["2026-11-18", "2026-11-20"]
    row = r["rows"][0]
    assert row["days"] == [10, 4] and row["total"] == 14 and row["amount"] == 14 * row["price"]
    assert [m["key"] for m in r["measures"]] == ["ordered", "printed", "counted", "issued", "sold", "returned"]
    wb = load_workbook(BytesIO(api["owner"].get("/api/reports/daily/?file=xlsx&period=all").content))
    assert "Sold" in wb.sheetnames and "Ordered" in wb.sheetnames
    assert api["owner"].get("/api/reports/daily/?file=pdf&period=all").content.startswith(b"%PDF")


def test_each_person_sees_their_part(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=0, method="unpaid", serials="1-10").status_code == 201
    assert [m["key"] for m in api["printer"].get("/api/reports/daily/").data["measures"]] == ["printed"]
    assert [m["key"] for m in api["store"].get("/api/reports/daily/").data["measures"]] == ["counted", "issued", "returned"]
    mine = api["sales"].get("/api/reports/daily/?measure=sold&period=all").data
    assert mine["totals"]["total"] == 10
    assert api["sales2"].get("/api/reports/daily/?measure=sold&period=all").data["totals"]["total"] == 0
    assert api["sales"].get("/api/reports/daily/?measure=ordered").data["measure"] == "received"  # not theirs: falls back
    assert api["printer2"].get("/api/reports/daily/?period=all").data["totals"]["total"] == 0  # another printer's jobs
