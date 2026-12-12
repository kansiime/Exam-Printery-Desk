"""Sign-in sessions, like the AWS console.

- Idle limit: a session ends after SESSION_IDLE_MINUTES with no activity.
- Maximum length: it ends SESSION_MAX_HOURS after signing in, even if active.
- The app warns before the end ("Stay signed in"), keeps all tabs in step, and every
  person can see and sign out their signed-in devices (managers: their workers' devices).

Background requests (alert polling, the session check itself) send `X-Activity: passive` and
do not count as activity, so an unattended screen still times out.
"""
import re
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.sessions.models import Session
from django.http import JsonResponse
from django.utils import timezone
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import User, UserSession

TOUCH_EVERY = timedelta(seconds=60)  # don't write last_seen on every request
EXEMPT = ("/api/auth/login/", "/api/auth/logout/", "/api/auth/csrf/", "/api/health/")
MESSAGES = {
    UserSession.End.IDLE: "You were signed out after {idle} of no activity. Sign in again.",
    UserSession.End.MAX: "Your session reached its {max} limit. Sign in again.",
    UserSession.End.REVOKED: "This device was signed out from another device. Sign in again.",
    UserSession.End.PASSWORD: "Your password was changed, so this device was signed out. Sign in again.",
    UserSession.End.SIGNED_OUT: "You signed out. Sign in again.",
}


def idle_limit():
    return timedelta(minutes=settings.SESSION_IDLE_MINUTES)


def max_length():
    return timedelta(hours=settings.SESSION_MAX_HOURS)


def human(td):
    mins = int(td.total_seconds() // 60)
    return f"{mins // 60} hour{'s' if mins // 60 != 1 else ''}" if mins % 60 == 0 and mins >= 60 else f"{mins} minutes"


def client_ip(request):
    fwd = request.headers.get("X-Forwarded-For", "")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None


def device_label(ua):
    ua = ua or ""
    browser = next((name for pat, name in [(r"Edg/", "Edge"), (r"SamsungBrowser", "Samsung Internet"), (r"OPR/|Opera", "Opera"),
                                           (r"Firefox/", "Firefox"), (r"Chrome/", "Chrome"), (r"Safari/", "Safari")] if re.search(pat, ua)), "Browser")
    system = next((name for pat, name in [(r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android phone"), (r"Windows", "Windows computer"),
                                          (r"Macintosh|Mac OS X", "Mac"), (r"Linux", "Linux computer")] if re.search(pat, ua)), "device")
    return f"{browser} on {system}"


def start(request, user):
    """Call right after login(): record this device and set the cookie to the maximum length."""
    now = timezone.now()
    request.session.set_expiry(int(max_length().total_seconds()))
    request.session.save()
    UserSession.objects.update_or_create(session_key=request.session.session_key, defaults={
        "user": user, "last_seen": now, "expires_at": now + max_length(), "ip": client_ip(request),
        "device": device_label(request.headers.get("User-Agent")), "ended_at": None, "end_reason": ""})


def end(session_keys, reason, by=None):
    """End sessions: mark them ended and delete Django's session so the cookie stops working."""
    keys = list(session_keys)
    UserSession.objects.filter(session_key__in=keys, ended_at__isnull=True).update(ended_at=timezone.now(), end_reason=reason, ended_by=by)
    Session.objects.filter(session_key__in=keys).delete()


def end_all(user, reason, by=None, keep=None):
    keys = UserSession.objects.filter(user=user, ended_at__isnull=True).exclude(session_key=keep or "").values_list("session_key", flat=True)
    end(keys, reason, by)


def status_payload(us):
    idle_end = us.last_seen + idle_limit()
    ends = min(idle_end, us.expires_at)
    return {"now": timezone.now(), "ends_at": ends, "idle_ends_at": idle_end, "max_ends_at": us.expires_at,
            "ends_because": "max" if us.expires_at <= idle_end else "idle",
            "idle_minutes": settings.SESSION_IDLE_MINUTES, "max_hours": settings.SESSION_MAX_HOURS}


class SessionGuardMiddleware:
    """Ends idle or too-long sessions, and keeps last_seen up to date on real activity."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        key = request.session.session_key if hasattr(request, "session") else None
        if (not user or not user.is_authenticated) and request.path.startswith("/api/") and not request.path.startswith(EXEMPT):
            # The session was already ended (e.g. signed out from another device): say why, once per old cookie.
            old = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
            ended = UserSession.objects.filter(session_key=old, ended_at__isnull=False).first() if old else None
            if ended and ended.end_reason != UserSession.End.SIGNED_OUT:
                msg = MESSAGES[ended.end_reason].format(idle=human(idle_limit()), max=human(max_length()))
                return JsonResponse({"detail": msg, "code": "session_ended", "reason": ended.end_reason}, status=401)
        if user and user.is_authenticated and key and not request.path.startswith(EXEMPT):
            now = timezone.now()
            us = UserSession.objects.filter(session_key=key).first()
            if us is None:  # signed in before sessions were tracked: start tracking now
                us = UserSession.objects.create(user=user, session_key=key, last_seen=now, expires_at=now + max_length(),
                                                ip=client_ip(request), device=device_label(request.headers.get("User-Agent")))
            reason = us.end_reason or (UserSession.End.MAX if now >= us.expires_at else
                                       UserSession.End.IDLE if now - us.last_seen >= idle_limit() else "")
            if us.ended_at or reason:
                if not us.ended_at:
                    end([key], reason)
                logout(request)
                msg = MESSAGES.get(reason, MESSAGES[UserSession.End.SIGNED_OUT]).format(idle=human(idle_limit()), max=human(max_length()))
                if request.path.startswith("/api/"):
                    return JsonResponse({"detail": msg, "code": "session_ended", "reason": reason}, status=401)
            elif request.headers.get("X-Activity") != "passive" and now - us.last_seen >= TOUCH_EVERY:
                UserSession.objects.filter(pk=us.pk).update(last_seen=now)
        return self.get_response(request)


def current(request):
    return UserSession.objects.filter(session_key=request.session.session_key, ended_at__isnull=True).first()


@api_view(["GET"])
def session_status(request):
    """How long this session has left (a passive check: doesn't count as activity)."""
    us = current(request)
    return Response(status_payload(us) if us else {"ended": True})


@api_view(["POST"])
def keep_alive(request):
    """'Stay signed in': counts as activity. The maximum length can't be extended."""
    us = current(request)
    if not us:
        return Response({"ended": True})
    UserSession.objects.filter(pk=us.pk).update(last_seen=timezone.now())
    us.refresh_from_db()
    return Response(status_payload(us))


def rows(user, request=None):
    out = []
    for s in UserSession.objects.filter(user=user, ended_at__isnull=True).order_by("-last_seen"):
        out.append({"id": s.id, "device": s.device, "ip": s.ip, "signed_in": s.created_at, "last_active": s.last_seen,
                    "expires_at": s.expires_at, "this_device": bool(request and s.session_key == request.session.session_key)})
    return out


@api_view(["GET"])
def my_sessions(request):
    recent = UserSession.objects.filter(user=request.user, ended_at__isnull=False).order_by("-ended_at")[:5]
    return Response({"active": rows(request.user, request),
                     "recent": [{"device": s.device, "ip": s.ip, "ended_at": s.ended_at, "why": s.get_end_reason_display()} for s in recent],
                     "idle_minutes": settings.SESSION_IDLE_MINUTES, "max_hours": settings.SESSION_MAX_HOURS})


@api_view(["POST"])
def end_my_session(request, session_id):
    s = UserSession.objects.filter(pk=session_id, user=request.user, ended_at__isnull=True).first()
    if not s:
        return Response(status=404)
    end([s.session_key], UserSession.End.REVOKED, by=request.user)
    return Response({"ok": True})


@api_view(["POST"])
def end_other_sessions(request):
    end_all(request.user, UserSession.End.REVOKED, by=request.user, keep=request.session.session_key)
    return Response({"ok": True})
