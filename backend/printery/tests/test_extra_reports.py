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
    assert api["printer"].get(f"/api/reports/{path}/").status_code == 403


def test_debts_by_age_adds_up(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=5000, due="2020-01-01", serials="1-10").status_code == 201  # owes 15,000, overdue
    wb = load_workbook(BytesIO(api["owner"].get("/api/reports/debts/").content))
    rows = [r for r in wb["Schools that owe"].iter_rows(values_only=True) if r and r[0] == "St Mary's SS"]
    assert rows and rows[0][5] == 15000 and sum(x for x in rows[0][6:10]) == 15000 and rows[0][10] == 15000


def test_sales_person_reports_cover_only_their_own(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=5000, due="2020-01-01", serials="1-10").status_code == 201
    for path in ("debts", "invoices", "schools", "my-copies"):
        mine = api["sales"].get(f"/api/reports/{path}/?period=all")
        assert mine.status_code == 200, (path, mine.content[:200])
        wb = load_workbook(BytesIO(mine.content))
        assert "By sales person" not in wb.sheetnames
        other = load_workbook(BytesIO(api["sales2"].get(f"/api/reports/{path}/?period=all").content))
        text = " ".join(str(c) for ws in other for row in ws.iter_rows(values_only=True) for c in row if c)
        assert "St Mary's SS" not in text  # not their school
    wb = load_workbook(BytesIO(api["sales"].get("/api/reports/my-copies/").content))
    held = [r for r in wb["My copies"].iter_rows(values_only=True) if r and r[0] and r[0] != "Total" and isinstance(r[1], int)]
    assert held and held[0][3] == 10  # sold 10
    assert api["store"].get("/api/reports/debts/").status_code == 403
    assert api["sales"].get("/api/reports/stock/").status_code == 403


def test_store_keeper_reports(api, team):
    full_flow(api, team)
    r = api["store"].get("/api/reports/stock/")
    wb = load_workbook(BytesIO(r.content))
    assert wb.sheetnames == ["In the store"]
    head = [c for row in wb["In the store"].iter_rows(values_only=True) for c in row if c]
    assert "Printed" not in head and "Sold" not in head  # blind to the printer's and the sales people's numbers
    g = load_workbook(BytesIO(api["store"].get("/api/reports/given-out/?period=all").content))
    assert g.sheetnames == ["By sales person", "Each hand-over"] and g["Each hand-over"].max_row > 3
    assert api["sales"].get("/api/reports/given-out/").status_code == 403


def test_printer_and_manager_reports(api, team):
    exam = full_flow(api, team)
    assert sell(api, exam, copies=10, paid=5000, serials="1-10").status_code == 201
    w = api["printer"].get("/api/reports/waiting-print/")
    assert w.status_code == 200 and load_workbook(BytesIO(w.content)).sheetnames == ["Waiting to print"]
    assert api["printer"].get("/api/reports/waiting-print/?file=pdf").content.startswith(b"%PDF")
    for path in ("cash", "checks"):
        r = api["owner"].get(f"/api/reports/{path}/?period=all")
        assert r.status_code == 200, r.content[:200]
        assert api["owner"].get(f"/api/reports/{path}/?file=pdf").content.startswith(b"%PDF")
        assert api["printer"].get(f"/api/reports/{path}/").status_code == 403
        assert api["sales"].get(f"/api/reports/{path}/").status_code == 403
    cash = load_workbook(BytesIO(api["owner"].get("/api/reports/cash/").content))["Where the cash is"]
    musa = [r for r in cash.iter_rows(values_only=True) if r and r[1] == "Musa"]
    assert musa and musa[0][2] == 5000  # cash he collected
    assert api["sales"].get("/api/reports/waiting-print/").status_code == 403
