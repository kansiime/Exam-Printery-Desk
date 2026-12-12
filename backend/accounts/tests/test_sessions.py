"""Sessions like the AWS console: idle limit, maximum length, warning data, devices, sign out everywhere."""
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User, UserSession

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def clear_throttle():
    cache.clear()


@pytest.fixture
def musa():
    return User.objects.create_user("musa", password="secret-pass-1", role="sales", first_name="Musa")


@pytest.fixture
def owner():
    return User.objects.create_user("boss", password="secret-pass-1", role="owner", first_name="Boss")


def signed_in(username, ua="Mozilla/5.0 (Linux; Android 14) Chrome/120.0 Mobile Safari/537.36"):
    c = APIClient(HTTP_USER_AGENT=ua)
    assert c.post("/api/auth/login/", {"username": username, "password": "secret-pass-1"}, format="json").status_code == 200
    return c


def age(user, minutes=0, hours=0, field="last_seen"):
    UserSession.objects.filter(user=user).update(**{field: timezone.now() - timedelta(minutes=minutes, hours=hours)})


def test_sign_in_records_the_device(musa):
    c = signed_in("musa")
    s = UserSession.objects.get(user=musa)
    assert s.device == "Chrome on Android phone" and s.ended_at is None
    st = c.get("/api/auth/session/").data
    assert st["idle_minutes"] == 60 and st["max_hours"] == 12 and st["ends_because"] == "idle"


def test_idle_session_ends_with_a_clear_message(musa, settings):
    c = signed_in("musa")
    age(musa, minutes=61)
    r = c.get("/api/auth/me/")
    assert r.status_code == 401 and r.json()["code"] == "session_ended" and r.json()["reason"] == "idle"
    assert "1 hour of no activity" in r.json()["detail"]
    assert c.get("/api/auth/me/").status_code in (401, 403)  # still signed out (the reason was given once)
    assert UserSession.objects.get(user=musa).end_reason == "idle"


def test_background_checks_dont_keep_a_session_alive(musa):
    c = signed_in("musa")
    age(musa, minutes=50)
    c.get("/api/auth/session/", HTTP_X_ACTIVITY="passive")
    c.get("/api/notifications/", HTTP_X_ACTIVITY="passive")
    s = UserSession.objects.get(user=musa)
    assert timezone.now() - s.last_seen >= timedelta(minutes=49)  # not refreshed
    c.get("/api/auth/me/")  # a real request is activity
    assert timezone.now() - UserSession.objects.get(user=musa).last_seen < timedelta(minutes=1)


def test_stay_signed_in_extends_idle_but_not_the_maximum(musa):
    c = signed_in("musa")
    age(musa, minutes=58)
    st = c.post("/api/auth/session/keep-alive/", {}, format="json").data
    assert st["ends_because"] == "idle"
    UserSession.objects.filter(user=musa).update(expires_at=timezone.now() + timedelta(minutes=5))
    st = c.post("/api/auth/session/keep-alive/", {}, format="json").data
    assert st["ends_because"] == "max"  # the maximum length can't be extended
    UserSession.objects.filter(user=musa).update(expires_at=timezone.now() - timedelta(seconds=1))
    r = c.get("/api/auth/me/")
    assert r.status_code == 401 and r.json()["reason"] == "max" and "12 hours limit" in r.json()["detail"]


def test_see_and_sign_out_other_devices(musa):
    phone = signed_in("musa")
    laptop = signed_in("musa", ua="Mozilla/5.0 (Windows NT 10.0) Chrome/120.0 Safari/537.36")
    mine = laptop.get("/api/auth/sessions/").data["active"]
    assert {d["device"] for d in mine} == {"Chrome on Android phone", "Chrome on Windows computer"}
    assert sum(d["this_device"] for d in mine) == 1
    phone_id = next(d["id"] for d in mine if not d["this_device"])
    assert laptop.post(f"/api/auth/sessions/{phone_id}/end/", {}, format="json").status_code == 200
    r = phone.get("/api/auth/me/")
    assert r.status_code == 401 and r.json()["reason"] == "revoked"
    assert laptop.get("/api/auth/me/").status_code == 200


def test_sign_out_everywhere_else_and_logout(musa):
    a, b, c = signed_in("musa"), signed_in("musa"), signed_in("musa")
    a.post("/api/auth/sessions/end-others/", {}, format="json")
    assert b.get("/api/auth/me/").status_code == 401 and c.get("/api/auth/me/").status_code == 401
    assert a.get("/api/auth/me/").status_code == 200
    a.post("/api/auth/logout/", {}, format="json")
    assert UserSession.objects.filter(user=musa, ended_at__isnull=True).count() == 0


def test_owner_can_sign_a_worker_out_everywhere(musa, owner):
    worker = signed_in("musa")
    boss = APIClient()
    boss.force_authenticate(owner)
    assert len(boss.get(f"/api/users/{musa.id}/sessions/").data) == 1
    boss.post(f"/api/users/{musa.id}/sessions/", {}, format="json")
    assert worker.get("/api/auth/me/").status_code == 401
    peer = APIClient()
    peer.force_authenticate(User.objects.create_user("sarah", password="x" * 10, role="sales"))
    assert peer.get(f"/api/users/{musa.id}/sessions/").status_code == 403


def test_password_change_signs_out_other_devices(musa):
    here, there = signed_in("musa"), signed_in("musa")
    r = here.post("/api/auth/password/change/", {"current_password": "secret-pass-1", "new_password": "brand-new-pass-9"}, format="json")
    assert r.status_code == 200
    assert here.get("/api/auth/me/").status_code == 200
    assert there.get("/api/auth/me/").status_code in (401, 403)
