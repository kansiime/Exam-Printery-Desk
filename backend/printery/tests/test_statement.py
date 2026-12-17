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


def test_sales_person_gets_a_pdf_of_what_they_sold(api, team):
    from printery.sales_report import sales_report
    exam = full_flow(api, team)  # Musa counted and accepted 40 copies
    sale = sell(api, exam, copies=20, paid=10000, serials="1-20", date="2026-11-20").data
    post(api["sales"], "/api/payments/", {"visit": sale["id"], "amount": 5000, "method": "cash"})
    post(api["store"], "/api/cash/", {"sales": team["sales"].id, "amount": 15000})
    team["sales"].commission_percent = 10
    team["sales"].save()

    r = sales_report(team["sales"], None, None)
    s = r["summary"]
    assert (s["copies_received"], s["copies_sold"], s["value"], s["collected"], s["handed_to_store"]) == (40, 20, 40000, 15000, 15000)
    assert (s["commission"], s["holding_now"], s["owed_by_schools_now"]) == (1500, 20, 25000)
    assert r["by_exam"][0]["copies"] == 20 and r["owing"][0]["school"] == "St Mary's SS"

    res = api["sales"].get("/api/sales-report/?period=all")
    assert res.status_code == 200 and res.content[:4] == b"%PDF" and "sales-report-Musa" in res["Content-Disposition"]
    res = api["sales"].get("/api/sales-report/?from=2026-11-01&to=2026-11-30&file=xlsx")
    assert res["Content-Disposition"].endswith('.xlsx"')
    # A sales person can't get someone else's; the manager can get anyone's.
    other = api["sales2"].get(f"/api/sales-report/?period=all&sales={team['sales'].id}&file=xlsx")
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(other.content))
    assert "Sarah" in str(wb["Summary"]["A1"].value) or any("Sarah" in str(c.value) for row in wb["Summary"].iter_rows() for c in row)
    assert api["owner"].get(f"/api/sales-report/?period=all&sales={team['sales'].id}").content[:4] == b"%PDF"
    assert api["owner"].get("/api/sales-report/").status_code == 400
    assert api["store"].get("/api/sales-report/").status_code == 403


def test_store_keeper_gets_a_pdf_of_their_work(api, team):
    from openpyxl import load_workbook

    from printery.store_report import store_report
    exam = full_flow(api, team, printed=98, counted=98)  # Sam counted 98 and issued 40, which Musa accepted
    issue = post(api["store"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 10, "serials": "41-50"})
    for _ in range(2):  # doesn't match, even after counting again
        api["sales"].post(f"/api/issues/{issue['id']}/accept/", {"counted": 9}, format="json")
    ret = post(api["store"], "/api/returns/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 5, "serials": "36-40"})
    post(api["sales"], f"/api/returns/{ret['id']}/confirm/", {"counted": 5})  # Musa's own count matches
    post(api["store"], "/api/cash/", {"sales": team["sales"].id, "amount": 20000})
    post(api["store"], "/api/handovers/", {"amount": 15000})

    r = store_report(team["store"], None, None)
    s = r["summary"]
    assert (s["counted"], s["issued"], s["accepted"], s["waiting"], s["not_matching"], s["returned"]) == (98, 50, 40, 10, 1, 5)
    assert (s["cash_received"], s["cash_handed"], s["cash_unconfirmed"], s["cash_held_now"]) == (20000, 15000, 15000, 5000)
    assert r["by_person"][0]["name"] == "Musa" and r["issues"][-1]["status"].startswith("Disputed: issued 10, counted 9")
    assert len(r["problems"]) == 1 and r["summary"]["problems_open"] == 1
    blind = store_report(team["store"], None, None, blind=True)
    assert "counted 9" not in blind["issues"][-1]["status"] and "counted 9" not in blind["problems"][0][4] and "Issued 10" in blind["problems"][0][4]  # the store's own copy stays blind

    res = api["store"].get("/api/store-report/?period=all")
    assert res.status_code == 200 and res.content[:4] == b"%PDF" and "store-report-Sam-all-time.pdf" in res["Content-Disposition"]
    wb = load_workbook(io.BytesIO(api["store"].get("/api/store-report/?period=all&file=xlsx").content))
    # The store keeper never sees how many were printed or ordered.
    text = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row if c.value is not None)
    assert "rinted" not in text.replace("from the printers", "") and "rdered" not in text
    assert api["owner"].get(f"/api/store-report/?period=all&store={team['store'].id}").content[:4] == b"%PDF"
    assert api["owner"].get("/api/store-report/").status_code == 400
    assert api["sales"].get("/api/store-report/").status_code == 403


def test_store_report_keeps_the_final_count_blind(api, team):
    from printery.store_report import store_report
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 50, "pages": 4}]})["id"]
    from printery.models import Exam
    from printery.tests.test_flow import photo
    p7 = Exam.objects.get(series_id=sid)
    run = post(api["printer"], "/api/prints/", {"exam": p7.id, "meter_before": 10, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 50, "spoilt": 0, "meter_after": 210, "photo_after": photo()}, fmt="multipart")
    post(api["store"], "/api/receipts/", {"exam": p7.id, "qty": 50})
    post(api["store"], "/api/issues/", {"exam": p7.id, "sales": team["sales"].id, "qty": 20})
    post(api["owner"], f"/api/series/{sid}/close/", {"action": "start"})
    own = store_report(team["store"], None, None, blind=True)
    assert own["summary"]["counted"] == 0 and own["left_out"] == ["BOT Term 1 2027"] and own["stock"][0]["in_store"] is None
    boss = store_report(team["store"], None, None)
    assert boss["summary"]["counted"] == 50 and boss["stock"][0]["in_store"] == 30


def test_printer_gets_a_pdf_of_their_jobs(api, team):
    from printery.printer_report import printer_report
    from printery.tests.test_flow import photo
    exam = full_flow(api, team, printed=98, meter_after=1000 + 98 * 8 + 2 + 40)  # 40 extra pages (5 copies)
    end = 1000 + 98 * 8 + 2 + 40
    post(api["printer"], "/api/other-prints/", {"description": "School letters", "machine": "Main copier", "meter_before": end + 10,
                                                "meter_after": end + 30, "photo_before": photo(), "photo_after": photo()}, fmt="multipart")
    other = post(api["owner"], "/api/exams/", {"name": "S.3 English", "ordered_qty": 50, "price": 2000, "pages": 4, "sides": 1})
    post(api["printer"], "/api/prints/", {"exam": other["id"], "machine": "Main copier", "meter_before": end + 30, "photo_before": photo()},
         fmt="multipart")  # started, not finished

    r = printer_report(team["printer"], None, None)
    s = r["summary"]
    assert (s["jobs"], s["finished"], s["unfinished"], s["copies"], s["extra"], s["spoilt"]) == (2, 1, 1, 98, 40, 2)
    assert (s["other_jobs"], s["other_pages"], s["gaps"], s["overlaps"]) == (1, 20, 1, 0)
    assert r["jobs"][0]["flag"].startswith("40 extra pages") and r["jobs"][1]["flag"] == "Not finished"
    assert r["gaps"][0]["problem"] == "10 pages with no record"

    res = api["printer"].get("/api/printer-report/?period=all")
    assert res.status_code == 200 and res.content[:4] == b"%PDF" and "printer-report-" in res["Content-Disposition"]
    wb = load_workbook(io.BytesIO(api["printer"].get("/api/printer-report/?period=all&file=xlsx").content))
    assert wb.sheetnames[:3] == ["Summary", "Print jobs", "By exam and class"]
    assert api["owner"].get(f"/api/printer-report/?period=all&printer={team['printer'].id}").content[:4] == b"%PDF"
    assert api["owner"].get("/api/printer-report/").status_code == 400
    assert api["store"].get("/api/printer-report/").status_code == 403
