"""Photos are kept in the database, so they survive deploys, and only signed-in staff can open them."""
import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from printery.models import StoredFile
from printery.tests.test_flow import api, photo, post, team  # noqa: F401

pytestmark = pytest.mark.django_db


def big_photo():
    buf = io.BytesIO()
    Image.effect_noise((3000, 2000), 80).convert("RGB").save(buf, "JPEG", quality=95)
    return SimpleUploadedFile("big.jpg", buf.getvalue(), content_type="image/jpeg")


def test_meter_photo_is_stored_in_the_database_and_served_to_staff_only(api, team):
    exam = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 10, "price": 1000})
    run = post(api["printer"], "/api/prints/", {"exam": exam["id"], "meter_before": 5, "photo_before": photo()}, fmt="multipart")
    url = run["photo_before"]
    assert url.startswith("/media/meter/")
    assert StoredFile.objects.filter(name=url.removeprefix("/media/")).exists()
    staff = APIClient()
    staff.force_login(team["owner"])
    r = staff.get(url)
    assert r.status_code == 200 and r["Content-Type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
    assert APIClient().get(url).status_code == 403
    assert staff.get("/media/meter/2020/01/gone.jpg").status_code == 404


def test_big_photos_are_shrunk(api, team):
    exam = post(api["owner"], "/api/exams/", {"name": "Mock", "ordered_qty": 10, "price": 1000})
    up = big_photo()
    size_before = up.size
    run = post(api["printer"], "/api/prints/", {"exam": exam["id"], "meter_before": 5, "photo_before": up}, fmt="multipart")
    row = StoredFile.objects.get(name=run["photo_before"].removeprefix("/media/"))
    assert row.size < size_before
    assert max(Image.open(io.BytesIO(bytes(row.content))).size) <= 1600
