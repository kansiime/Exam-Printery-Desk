"""A school's full account when its debt is opened."""
import io

import pytest
from openpyxl import load_workbook

from accounts.models import User
from printery.tests.test_flow import api, client_for, full_flow, post, sell, team  # noqa: F401

pytestmark = pytest.mark.django_db


def test_school_statement_shows_every_sale_payment_and_promise(api, team):
    exam = full_flow(api, team)
    first = sell(api, exam, copies=20, paid=10000, due="2026-11-25", serials="1-20").data  # 40,000 value, owes 30,000
    sid = first["school"]
    second = sell(api, exam, school=sid, copies=10, paid=0, method="unpaid", serials="21-30", note_no="0013", date="2026-11-22").data
    post(api["sales"], "/api/payments/", {"visit": first["id"], "amount": 15000, "method": "momo", "momo_id": "MP12345"})
    post(api["sales"], "/api/debt-notes/", {"school": sid, "text": "Bursar will pay the rest on Friday", "promised_amount": 20000,
                                            "promised_date": "2030-01-10"})

    r = api["owner"].get(f"/api/schools/{sid}/statement/")
    assert r.status_code == 200, r.data
    st = r.data
    assert st["school"]["name"] == "St Mary's SS" and st["school"]["phone"] == "0772000000" and st["school"]["sellers"] == ["Musa"]
    sm = st["summary"]
    assert (sm["sales"], sm["copies"], sm["value"], sm["paid"], sm["owes"]) == (2, 30, 60000, 25000, 35000)
    assert sm["overdue"] == 15000 and sm["last_payment"]["amount"] == 15000 and sm["last_payment"]["ref"] == "MP12345"
    a = next(s for s in st["sales"] if s["id"] == first["id"])
    assert [p["amount"] for p in a["payments"]] == [10000, 15000] and a["status"] == "Overdue" and a["note_no"] == "0012"
    assert a["serials"] == "1-20"
    assert [x["balance"] for x in st["lines"]][-1] == 35000 and st["lines"][0]["charge"] == 40000
    assert st["promise"]["state"] == "Waiting" and st["promise"]["promised_amount"] == 20000

    res = api["owner"].get(f"/api/schools/{sid}/statement/excel/")
    wb = load_workbook(io.BytesIO(res.content))
    assert wb.sheetnames == ["Summary", "Statement", "Sales", "Payments", "Notes and promises"]
    rows = [x for x in wb["Statement"].iter_rows(values_only=True)]
    assert rows[-1][4] == 35000

    # The sales person who sold there can open it; another sales person can't.
    assert api["sales"].get(f"/api/schools/{sid}/statement/").status_code == 200
    other = User.objects.create_user("zed", password="secret-pass-1", role="sales")
    assert client_for(other).get(f"/api/schools/{sid}/statement/").status_code == 404
    assert api["store"].get(f"/api/schools/{sid}/statement/").status_code == 403


def test_reports_come_as_pdf_too(api, team):
    exam = full_flow(api, team)
    sale = sell(api, exam, copies=20, paid=10000, serials="1-20").data
    r = api["owner"].get(f"/api/schools/{sale['school']}/statement/excel/?file=pdf")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content[:4] == b"%PDF"
    assert 'statement-St-Mary-s-SS.pdf' in r["Content-Disposition"]
    assert api["sales"].get(f"/api/schools/{sale['school']}/statement/excel/?file=pdf").content[:4] == b"%PDF"
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 10, "pages": 4}]})["id"]
    for url in [f"/api/series/{sid}/excel/", "/api/series-excel/", "/api/printed/excel/?year=2027&term=1", "/api/reports/excel/"]:
        r = api["owner"].get(url + ("&" if "?" in url else "?") + "file=pdf")
        assert r.status_code == 200 and r.content[:4] == b"%PDF", url
        assert r["Content-Disposition"].endswith('.pdf"'), url
