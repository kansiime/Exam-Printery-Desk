"""The report library's extra reports: debts by age, stock, schools and invoices, as Excel and PDF."""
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


@pytest.mark.parametrize("path,sheets", [
    ("debts", ["Schools that owe", "By sales person", "Unpaid invoices"]),
    ("stock", ["By class", "With each sales person"]),
    ("schools", ["Schools"]),
    ("invoices", ["Invoices", "By school", "By sales person"]),
])
def test_report_downloads(api, team, path, sheets):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=5000, due="2020-01-01", serials="1-10").status_code == 201
    r = api["owner"].get(f"/api/reports/{path}/?from=2026-11-01&to=2026-11-30")
    assert r.status_code == 200, r.content[:300]
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames[:len(sheets)] == sheets
    pdf = api["owner"].get(f"/api/reports/{path}/?from=2026-11-01&to=2026-11-30&file=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert api["sales"].get(f"/api/reports/{path}/").status_code == 403


def test_debts_by_age_adds_up(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=5000, due="2020-01-01", serials="1-10").status_code == 201  # owes 15,000, overdue
    wb = load_workbook(BytesIO(api["owner"].get("/api/reports/debts/").content))
    rows = [r for r in wb["Schools that owe"].iter_rows(values_only=True) if r and r[0] == "St Mary's SS"]
    assert rows and rows[0][5] == 15000 and sum(x for x in rows[0][6:10]) == 15000 and rows[0][10] == 15000
