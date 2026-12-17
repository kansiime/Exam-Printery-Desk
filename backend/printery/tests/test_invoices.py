"""Invoices: every class a sales person gives one school on one day goes on one invoice."""
import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from printery.invoices import facts
from printery.models import Visit
from printery.receipts import check_code
from printery.tests.test_flow import full_flow, post, sell
from printery.tests.test_team_and_notifications import api, team  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_throttle():
    cache.clear()


def test_one_invoice_for_the_delivery(api, team):
    exam = full_flow(api, team)
    first = sell(api, exam, copies=10, paid=0, method="unpaid", due="2026-12-05", serials="1-10").data
    second = sell(api, exam, school=first["school"], copies=5, paid=4000, serials="11-15", note_no="0013").data
    other_day = sell(api, exam, school=first["school"], copies=3, paid=6000, date="2026-11-21", serials="16-18", note_no="0014").data

    info = api["sales"].get(f"/api/receipts/invoice/{second['id']}/").data
    assert info["number"] == f"INV-{first['id']:06d}"  # numbered by the delivery's first visit
    assert info["total"] == 30000 and info["balance"] == 26000 and info["lines"] == 2
    assert "15 copies" in info["whatsapp_text"] and "balance due UGX 26,000 by 05 Dec 2026" in info["whatsapp_text"]
    assert api["sales"].get(f"/api/receipts/invoice/{first['id']}/").data["path"] == info["path"]
    assert api["sales"].get(f"/api/receipts/invoice/{other_day['id']}/").data["number"] == f"INV-{other_day['id']:06d}"
    assert api["sales2"].get(f"/api/receipts/invoice/{first['id']}/").status_code == 404

    post(api["sales"], "/api/payments/", {"visit": first["id"], "amount": 6000, "method": "cash"})
    f = facts(Visit.all_objects.get(pk=first["id"]))
    assert f["later"] == 6000 and f["balance"] == 20000 and f["notes"] == ["0012", "0013"]

    anon = APIClient()
    r = anon.get(info["path"])
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert "invoice-INV-" in r["Content-Disposition"]
    assert anon.get(f"/api/r/invoice/{first['id']}/{check_code('sale', first['id'])}/").status_code == 404  # a sale code isn't an invoice code


def test_invoices_in_owner_report(api, team):
    exam = full_flow(api, team)
    first = sell(api, exam, copies=10, paid=0, method="unpaid", due="2020-01-01", serials="1-10").data
    sell(api, exam, school=first["school"], copies=5, paid=4000, serials="11-15", note_no="0013")
    sell(api, exam, school=first["school"], copies=3, paid=6000, date="2026-11-21", serials="16-18", note_no="0014")
    inv = api["owner"].get("/api/reports/?from=2026-11-01&to=2026-11-30").data["invoices"]
    assert [i["number"] for i in inv] == [f"INV-{first['id'] + 2:06d}", f"INV-{first['id']:06d}"]  # newest first
    assert inv[1]["copies"] == 15 and inv[1]["total"] == 30000 and inv[1]["balance"] == 26000 and inv[1]["status"] == "overdue"
    assert inv[0]["status"] == "paid"
    r = api["owner"].get("/api/reports/excel/?from=2026-11-01&to=2026-11-30")
    from io import BytesIO
    from openpyxl import load_workbook
    ws = load_workbook(BytesIO(r.content))["Invoices"]
    assert ws.max_row == 3 and ws["A2"].value.startswith("INV-")
