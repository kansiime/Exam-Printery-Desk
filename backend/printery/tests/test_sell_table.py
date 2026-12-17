"""Selling several classes to one school in one table: one delivery note, one photo, one payment."""
import json
import uuid

import pytest
from django.core.cache import cache

from printery.models import Visit
from printery.tests.test_flow import findings, photo, post
from printery.tests.test_team_and_notifications import api, team  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_throttle():
    cache.clear()


def stocked(api, team, name, price):
    exam = post(api["owner"], "/api/exams/", {"name": name, "ordered_qty": 50, "price": price, "pages": 2, "sides": 1})
    run = post(api["printer"], "/api/prints/", {"exam": exam["id"], "machine": "Main copier", "meter_before": 1000, "photo_before": photo()}, fmt="multipart")
    post(api["printer"], f"/api/prints/{run['id']}/finish/", {"qty": 50, "spoilt": 0, "meter_after": 1100, "photo_after": photo()}, fmt="multipart")
    post(api["store"], "/api/receipts/", {"exam": exam["id"], "qty": 50})
    issue = post(api["store"], "/api/issues/", {"exam": exam["id"], "sales": team["sales"].id, "qty": 40})
    post(api["sales"], f"/api/issues/{issue['id']}/accept/", {"counted": 40})
    return exam


def batch(api, lines, **over):
    data = {"client_id": str(uuid.uuid4()), "lines": json.dumps(lines), "new_school.name": "Kisubi PS", "new_school.phone": "0772000001",
            "date": "2026-11-20", "paid": 0, "method": "cash", "note_no": "D-100", "note_photo": photo("note.jpg")}
    data.update(over)
    if "school" in over:
        data = {k: v for k, v in data.items() if not k.startswith("new_school.")}
    return api["sales"].post("/api/visits/batch/", data, format="multipart")


def test_several_classes_in_one_go(api, team):
    p7 = stocked(api, team, "EOT · P.7", 800)
    p6 = stocked(api, team, "EOT · P.6", 700)
    cid = str(uuid.uuid4())
    r = batch(api, [{"exam": p7["id"], "copies": 20}, {"exam": p6["id"], "copies": 10}, {"exam": p6["id"] + 999, "copies": 0}],
              paid=20000, client_id=cid)
    assert r.status_code == 201, r.data
    vs = list(Visit.objects.filter(id__in=r.data["ids"]).order_by("id"))
    assert [(v.copies, v.paid) for v in vs] == [(20, 16000), (10, 4000)]  # paid fills the classes in order
    assert {v.note_no for v in vs} == {"D-100"} and vs[0].school_id == vs[1].school_id and vs[1].note_photo.name == vs[0].note_photo.name

    again = batch(api, [{"exam": p7["id"], "copies": 20}, {"exam": p6["id"], "copies": 10}], paid=20000, client_id=cid)
    assert again.status_code == 200 and again.data["ids"] == r.data["ids"]  # an offline retry makes no duplicates

    inv = api["sales"].get(f"/api/receipts/invoice/{vs[1].id}/").data
    assert inv["total"] == 23000 and inv["balance"] == 3000 and inv["lines"] == 2
    assert not any("D-100" in f for f in findings(api))  # one note for one delivery is fine

    # Too many copies: nothing is saved, and the class is named.
    r = batch(api, [{"exam": p7["id"], "copies": 5}, {"exam": p6["id"], "copies": 31}], note_no="D-101", school=vs[0].school_id)
    assert r.status_code == 400 and "EOT · P.6" in str(r.data) and not Visit.objects.filter(note_no="D-101").exists()
    assert batch(api, [{"exam": p7["id"], "copies": 1}], paid=999999, note_no="D-102").status_code == 400
    assert batch(api, [], note_no="D-103").status_code == 400


def test_no_delivery_note_book(api, team):
    """Without a delivery note book: the app numbers the note, and the signed photo is added later."""
    p7 = stocked(api, team, "EOT · P.7", 800)
    p6 = stocked(api, team, "EOT · P.6", 700)
    data = {"client_id": str(uuid.uuid4()), "lines": json.dumps([{"exam": p7["id"], "copies": 2}, {"exam": p6["id"], "copies": 3}]),
            "new_school.name": "Nansana PS", "new_school.candidates": "", "date": "2026-11-20", "paid": 0, "method": "unpaid", "note_no": ""}
    r = api["sales"].post("/api/visits/batch/", data, format="multipart")
    assert r.status_code == 201, r.data
    vs = list(Visit.objects.filter(id__in=r.data["ids"]).order_by("id"))
    assert r.data["note_no"] == f"DN-{vs[0].id:06d}" and {v.note_no for v in vs} == {r.data["note_no"]}
    assert vs[0].school.candidates == 0 and not vs[0].note_photo

    assert api["sales2"].post(f"/api/visits/{vs[1].id}/photo/", {"note_photo": photo()}, format="multipart").status_code in (403, 404)
    ok = api["sales"].post(f"/api/visits/{vs[1].id}/photo/", {"note_photo": photo()}, format="multipart")
    assert ok.status_code == 200, ok.data
    assert all(v.note_photo for v in Visit.objects.filter(id__in=r.data["ids"]))  # one photo for the whole delivery
    again = api["sales"].post(f"/api/visits/{vs[0].id}/photo/", {"note_photo": photo()}, format="multipart")
    assert again.status_code == 400  # never replaced
