"""What was printed in a school term: term exams by class, other print orders, other copier jobs."""
import io
from datetime import datetime

import pytest
from django.utils import timezone
from openpyxl import load_workbook

from printery.models import Exam, OtherPrint, PrintRun
from printery.tests.test_flow import photo, post
from printery.tests.test_team_and_notifications import api, team  # noqa: F401

pytestmark = pytest.mark.django_db


def at(y, m, d):
    return timezone.make_aware(datetime(y, m, d, 10))


def order(api, kind, levels, qty, term=2, year=2027):
    r = api["owner"].post("/api/series/", {"kind": kind, "term": term, "year": year, "lower_price": 1000, "upper_price": 1500,
                                           "numbered": False, "lines": [{"level": lv, "qty": qty, "pages": 4} for lv in levels]}, format="json")
    assert r.status_code == 201, r.data
    return r.data["id"]


def print_exam(api, exam, qty, when, meter):
    run = post(api["printer"], "/api/prints/", {"exam": exam.id, "meter_before": meter, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": qty, "spoilt": 1, "meter_after": meter + qty * exam.pages + 1,
                                                             "photo_after": photo()}, fmt="multipart")
    PrintRun.objects.filter(pk=run["id"]).update(done_at=when)
    return meter + qty * exam.pages + 1


def test_term_printing_adds_up_bot_mot_eot_by_class_and_other_printing(api, team):
    bot = order(api, "BOT", ["P1", "P7"], 400)
    mot = order(api, "MOT", ["P7"], 300)
    api["owner"].post(f"/api/series/{bot}/order/", {"lines": [{"level": "P7", "qty": 200, "pages": 4}]}, format="json")
    other_term = order(api, "EOT", ["P7"], 50, term=1)
    meter = 1000
    for e in Exam.objects.filter(series_id__in=[bot, mot, other_term]):
        meter = print_exam(api, e, e.ordered_qty, at(2027, 6, 3), meter)
    # A print order that isn't a term exam: counts in the term it was printed.
    inside = post(api["owner"], "/api/exams/", {"name": "S.6 Physics mock", "ordered_qty": 30, "price": 2000, "pages": 10, "sides": 1, "numbered": False})
    outside = post(api["owner"], "/api/exams/", {"name": "Old job", "ordered_qty": 10, "price": 2000, "pages": 10, "sides": 1, "numbered": False})
    meter = print_exam(api, Exam.objects.get(pk=inside["id"]), 30, at(2027, 7, 1), meter)
    meter = print_exam(api, Exam.objects.get(pk=outside["id"]), 10, at(2027, 3, 1), meter)
    job = OtherPrint.objects.create(description="Church programmes", meter_before=meter, meter_after=meter + 120, created_by=team["printer"])
    OtherPrint.objects.filter(pk=job.pk).update(created_at=at(2027, 7, 2))

    r = api["owner"].get("/api/printed/?year=2027&term=2").data
    assert (r["starts"], r["ends"], r["dates_set"]) == (datetime(2027, 5, 1).date(), datetime(2027, 8, 31).date(), False)
    t = r["totals"]
    assert t["term_exams"]["copies"] == 400 + 400 + 200 + 300 and t["other_orders"]["copies"] == 30 and t["other_jobs"]["pages"] == 120
    assert t["all"]["copies"] == 1330
    p7 = next(c for c in r["by_class"] if c["level"] == "P7")
    assert (p7["BOT"], p7["MOT"], p7["EOT"], p7["copies"], p7["ordered"]) == (600, 300, 0, 900, 900)
    assert [x["title"] for x in r["by_exam"]] == ["BOT Term 2 2027", "MOT Term 2 2027"] and r["by_exam"][0]["orders"] == 2
    assert [x["name"] for x in r["other_orders"]] == ["S.6 Physics mock"]
    assert r["by_printer"][0]["name"] == "Peter" and {"year": 2027, "term": 1, "title": "Term 1 2027"} in r["terms"]

    # Real term dates move other printing in or out of the term.
    assert api["owner"].post("/api/term-dates/", {"year": 2027, "term": 2, "starts": "2027-05-20", "ends": "2027-06-30"}, format="json").status_code == 200
    r = api["owner"].get("/api/printed/?year=2027&term=2").data
    assert r["dates_set"] and r["totals"]["other_orders"]["copies"] == 0 and r["totals"]["term_exams"]["copies"] == 1300
    assert api["owner"].post("/api/term-dates/", {"year": 2027, "term": 1, "starts": "2027-02-01", "ends": "2027-05-25"}, format="json").status_code == 400

    res = api["owner"].get("/api/printed/excel/?year=2027&term=2")
    wb = load_workbook(io.BytesIO(res.content))
    assert wb.sheetnames == ["Summary", "By class", "By exam", "Other print orders", "Other copier jobs", "By printer", "By copier",
                             "By week", "Paper", "Every term"]
    rows = [x for x in wb["By class"].iter_rows(values_only=True)]
    head = rows[2]
    p7_row = next(x for x in rows if x[0] == "P.7")
    assert p7_row[head.index("BOT copies printed")] == 600 and p7_row[head.index("Total copies printed")] == 900
    assert api["sales"].get("/api/printed/").status_code == 403
