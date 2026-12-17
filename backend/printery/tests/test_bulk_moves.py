"""The stock table issues or takes back several classes at once, all or nothing."""
import pytest

from printery.models import Issue, Return
from printery.tests.test_flow import api, full_flow, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def make_exam(api, team, name):
    e = post(api["owner"], "/api/exams/", {"name": name, "ordered_qty": 50, "price": 1500, "pages": 4, "sides": 1, "numbered": False})
    run = post(api["printer"], "/api/prints/", {"exam": e["id"]})
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 50, "spoilt": 0})
    post(api["store"], "/api/receipts/", {"exam": e["id"], "qty": 50})
    return e


def test_bulk_issue_and_return(api, team):
    a, b = make_exam(api, team, "EOT · P.7"), make_exam(api, team, "EOT · P.6")
    made = post(api["owner"], "/api/issues/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 20}, {"exam": b["id"], "qty": 0}, {"exam": b["id"], "qty": 30}]})
    assert len(made) == 2 and Issue.objects.count() == 2
    bad = api["store"].post("/api/issues/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 5}, {"exam": b["id"], "qty": 999}]}, format="json")
    assert bad.status_code == 400 and "20" in bad.data["detail"] and Issue.objects.count() == 2  # nothing saved
    for x in Issue.objects.all():
        post(api["store"], f"/api/issues/{x.id}/handover/", {})
        post(api["sales"], f"/api/issues/{x.id}/accept/", {"counted": x.qty})
    back = post(api["store"], "/api/returns/bulk/", {"sales": team["sales"].id, "rows": [{"exam": a["id"], "qty": 4}, {"exam": b["id"], "qty": 6}]})
    assert len(back) == 2 and Return.objects.count() == 2
    assert api["store"].post("/api/returns/bulk/", {"sales": team["sales"].id, "rows": []}, format="json").status_code == 400


def test_reports_show_hand_overs_waiting_and_decisions(api, team):
    from printery.manager_report import manager_report, workbook as mwb
    from printery.sales_report import sales_report, workbook as swb
    from printery.store_report import store_report, workbook as stwb
    a = make_exam(api, team, "EOT · P.7")
    issue = post(api["owner"], "/api/issues/", {"exam": a["id"], "sales": team["sales"].id, "qty": 20})
    post(api["store"], f"/api/issues/{issue['id']}/handover/", {})
    api["sales"].post(f"/api/issues/{issue['id']}/accept/", {"counted": 19}, format="json")
    post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 19})
    post(api["owner"], f"/api/issues/{issue['id']}/resolve/", {"qty": 19})
    back = post(api["sales"], "/api/returns/hand-back/", {"exam": a["id"], "counted": 4})

    st = store_report(team["store"], None, None, blind=True)
    assert st["issues"][0]["given_by"].endswith("(owner/manager)") and st["issues"][0]["handed"]
    assert "decided 19" in st["issues"][0]["status"]
    hb = next(x for x in st["returns"] if x["status"].startswith("Handed back")) if st["returns"] else None
    assert hb is None  # not counted by this store keeper yet, so not in their returns
    assert st["summary"]["decided"] == 1
    sa = sales_report(team["sales"], None, None, blind=True)
    assert [w["what"] for w in sa["waiting"]] == ["Copies you handed back"] and sa["waiting"][0]["yours"] == 4
    assert "decided 19" in sa["stock"][0]["how"]
    m = manager_report(team["owner"], None, None)
    assert m["count_total"] == 1 and m["mine"]["decided"][0]["what"] == "Copies issued" and m["mine"]["gave"][0]["copies"] == 19
    for wb in (stwb(st), swb(sa), mwb(m)):
        assert "Count problems" in wb.sheetnames
    post(api["store"], f"/api/returns/{back['id']}/count/", {"qty": 4})
    st = store_report(team["store"], None, None, blind=True)
    assert st["returns"][0]["started"] == "Handed back by the sales person" and st["returns"][0]["status"] == "Both counts matched"
