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
