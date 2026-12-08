"""Orders are counted in copies only: the meter check works out the pages per copy itself."""
import pytest

from printery.models import Exam
from printery.tests.test_flow import api, findings, photo, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def print_job(api, exam_id, before, after, qty, spoilt=0):
    run = post(api["printer"], "/api/prints/", {"exam": exam_id, "machine": "Main copier", "meter_before": before, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": qty, "spoilt": spoilt, "meter_after": after, "photo_after": photo()}, fmt="multipart")


def test_an_order_needs_no_pages(api):
    e = post(api["owner"], "/api/exams/", {"name": "S.4 Maths Mock", "ordered_qty": 100, "price": 2000, "sides": 1})
    assert Exam.objects.get(pk=e["id"]).pages is None
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 400}, {"level": "P6", "qty": 300}]})["id"]
    assert sorted(Exam.objects.filter(series_id=sid).values_list("ordered_qty", flat=True)) == [300, 400]


def test_clean_printing_passes(api):
    e = post(api["owner"], "/api/exams/", {"name": "S.4 Maths Mock", "ordered_qty": 100, "price": 2000, "sides": 1})
    print_job(api, e["id"], 1000, 1000 + 100 * 8 + 2, 100, spoilt=2)  # 8 pages per copy, 2 spoilt
    assert not [f for f in findings(api) if "pages" in f]


def test_copies_printed_but_not_posted_show(api):
    e = post(api["owner"], "/api/exams/", {"name": "S.4 Maths Mock", "ordered_qty": 400, "price": 2000, "sides": 1})
    print_job(api, e["id"], 1000, 1000 + 450 * 12, 400)  # printed 450 of a 12-page paper, posted 400
    text = " ".join(findings(api))
    assert "13.50 pages per copy, not a whole number" in text


def test_an_earlier_order_tells_how_many_extra(api):
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 400}]})["id"]
    post(api["owner"], f"/api/series/{sid}/order/", {"lines": [{"level": "P7", "qty": 400}]})
    first, second = Exam.objects.filter(series_id=sid).order_by("order_no")
    print_job(api, first.id, 1000, 1000 + 400 * 12, 400)
    print_job(api, second.id, 1000 + 400 * 12, 1000 + 400 * 12 + 450 * 12, 400)  # printed 450, posted 400
    assert "this paper show it has 12 pages, so the meter shows about 600 extra pages, about 50 extra copies" in " ".join(findings(api))


def test_the_same_paper_must_come_to_the_same_length(api):
    sid = post(api["owner"], "/api/series/", {"kind": "BOT", "term": 1, "year": 2027, "lower_price": 1000, "upper_price": 1500,
                                             "numbered": False, "lines": [{"level": "P7", "qty": 400}]})["id"]
    post(api["owner"], f"/api/series/{sid}/order/", {"lines": [{"level": "P7", "qty": 200}]})
    first, second = Exam.objects.filter(series_id=sid).order_by("order_no")
    print_job(api, first.id, 1000, 1000 + 400 * 12, 400)
    print_job(api, second.id, 1000 + 400 * 12, 1000 + 400 * 12 + 200 * 13, 200)  # 13 per copy: 200 extra copies hidden
    text = " ".join(findings(api))
    assert "same paper came to different lengths" in text and "BOT Term 1 2027 · P.7 12 pages per copy" in text
    assert "(order 2) 13 (about 16 extra copies)" in text
