"""Who gets told what. Every event in the printery creates in-app notifications;
the phone app polls for them and rings."""
import hashlib
import json
import logging
import threading

from django.db import IntegrityError, transaction
from django.db.models import Q

from accounts.models import User

from .branching import ALL, scope, use_branch
from .models import Notification, PushSubscription

log = logging.getLogger(__name__)
OWNER, MANAGER = User.Role.OWNER, User.Role.MANAGER
PRINTER, STORE, SALES = User.Role.PRINTER, User.Role.STORE, User.Role.SALES


def people(*roles, level=None):
    """Active people with these roles in the branch in force.

    OWNER means whoever runs the branch: its managers. The super admin also gets the message when
    the branch has no manager, when it is urgent, or when no single branch is in force.
    """
    qs = User.objects.filter(is_active=True)
    s = scope()
    workers = [r for r in roles if r != OWNER] + ([MANAGER] if OWNER in roles else [])
    found = qs.filter(role__in=workers, is_superuser=False)
    if s != ALL:
        found = found.filter(branch_id=s) if s is not None else found.filter(branch__isnull=True)
    found = list(found)
    if OWNER in roles:
        has_manager = any(u.role == MANAGER for u in found)
        if s == ALL or not has_manager or str(level) == Notification.Level.URGENT:
            found += list(qs.filter(Q(role=OWNER) | Q(is_superuser=True)))
    return list({u.id: u for u in found}.values())


def admins():
    """Every active super admin (the business owner and anyone made superuser)."""
    return list(User.objects.filter(is_active=True).filter(Q(role=OWNER) | Q(is_superuser=True)))


# Screens a super admin can't open; their copy of the alert points to the nearest one they can.
ADMIN_LINK = {"/field": "/owner", "/field/copies": "/owner", "/field/report": "/owner"}


def admin_link(link):
    path = (link or "").split("?")[0]
    return ADMIN_LINK.get(path, link)


def _actor():
    """The person whose request caused this alert, so they aren't told about their own action."""
    try:
        from simple_history.models import HistoricalRecords
        user = getattr(getattr(HistoricalRecords.context, "request", None), "user", None)
        return user if getattr(user, "is_authenticated", False) else None
    except Exception:
        return None


def tell(recipients, title, body="", link="", level=Notification.Level.INFO, photos=None, key="", exclude=None, automatic=False):
    """Create one notification per person (after the current save commits).

    The super admin also gets a copy of every alert, from every branch, saying which branch it
    came from and who it went to, unless they caused it or already got it themselves.
    automatic=True for reminders the system sends by itself (whoever's request happened to run them didn't cause them).
    """
    recipients = list({u.id: u for u in recipients if u}.values())
    branch = scope()
    actor = None if automatic else _actor()

    def write():
        sent = []
        for user in recipients:
            if exclude is not None and user.id == exclude.id:
                continue
            if _send(user, title, body, link, level, photos, key):
                sent.append(user)
        _copy_to_admins(recipients, sent, branch, actor, exclude, title, body, link, level, photos, key)
    transaction.on_commit(write)


def link_for(user, link):
    """Point a store or sales link at the page this person can open (the same alert can go to both)."""
    path = (link or "").split("?")[0]
    role = getattr(user, "role", "")
    if role == "sales" and path.startswith("/store"):
        return "/field/copies"
    if role == "store" and path.startswith("/field"):
        return "/store"
    return link


def _send(user, title, body, link, level, photos, key):
    link = link_for(user, link)
    try:
        with transaction.atomic():
            Notification.objects.create(recipient=user, level=level, title=title[:200], body=body, link=link,
                                        photos=[p for p in (photos or []) if p], key=key[:64])
    except IntegrityError:
        return False  # this person already has this warning
    push(user, title, body, link, level)
    if user.is_admin and str(level) == Notification.Level.URGENT:
        text_admin(user, title, body)
    return True


def _copy_to_admins(recipients, sent, branch, actor, exclude, title, body, link, level, photos, key):
    if not sent:
        return  # nobody was told (or it was a repeat), so there is nothing new to copy
    told = {u.id for u in recipients}
    skip = told | {x.id for x in (actor, exclude) if x is not None}
    bosses = [a for a in admins() if a.id not in skip]
    if not bosses:
        return
    where = ""
    if isinstance(branch, int):
        from accounts.models import Branch
        where = Branch.objects.filter(pk=branch).values_list("name", flat=True).first() or ""
    to = ", ".join(f"{u.display_name} ({u.get_role_display()})" for u in sent)
    copy_title = f"{where} · {title}" if where else title
    copy_body = f"Sent to {to}." + (f" {body}" if body else "")
    copy_key = ("copy:" + key)[:64] if key else ""
    for a in bosses:
        _send(a, copy_title, copy_body, admin_link(link), level, photos, copy_key)


def text_admin(user, title, body):
    """Urgent alerts also reach the super admin by SMS, in case the app is closed or offline."""
    from django.conf import settings
    if not getattr(settings, "ADMIN_URGENT_SMS", True):
        return
    phone = user.phone or getattr(settings, "OWNER_PHONE", "")
    if not phone:
        return
    from .sms import send_sms
    msg = f"{getattr(settings, 'BUSINESS_NAME', 'Printery')} URGENT: {title}. {body}"[:459]
    threading.Thread(target=lambda: _safe_sms(send_sms, phone, msg), daemon=True).start()


def _safe_sms(send, phone, msg):
    try:
        send(phone, msg)
    except Exception:
        log.exception("urgent SMS to the super admin failed")


def push(user, title, body, link, level):
    """Also alert the person's phones while the app is closed (Web Push), in the background."""
    from django.conf import settings

    from .extras import vapid_keys
    subs = list(PushSubscription.objects.filter(user=user))
    if not subs:
        return
    private_key = vapid_keys()[1]
    payload = json.dumps({"title": title[:120], "body": body[:240], "link": link or "/", "level": str(level)})

    def send():
        from pywebpush import WebPushException, webpush
        for s in subs:
            try:
                webpush({"endpoint": s.endpoint, "keys": {"p256dh": s.p256dh, "auth": s.auth}}, payload,
                        vapid_private_key=private_key, vapid_claims={"sub": settings.VAPID_SUBJECT}, ttl=86400,
                        headers={"Urgency": "high" if str(level) == "urgent" else "normal"})
            except WebPushException as e:
                if getattr(e, "response", None) is not None and e.response.status_code in (404, 410):
                    PushSubscription.objects.filter(pk=s.pk).delete()  # phone unsubscribed
                else:
                    log.warning("push to %s failed: %s", user, e)
            except Exception:
                log.exception("push failed")
    threading.Thread(target=send, daemon=True).start()


def tell_roles(roles, title, body="", link="", level=Notification.Level.INFO, **kwargs):
    tell(people(*roles, level=level), title, body, link, level, **kwargs)


def check_findings():
    """Ring the owner for every new serious fraud warning (each warning only once)."""
    from .services import audit
    branch = scope()  # the warnings are about the branch that made the change

    def run():
        with use_branch(branch):
            _ring(audit)

    transaction.on_commit(run)


def _ring(audit):
    try:
        findings = [f for f in audit()["findings"] if f["level"] == "bad"]
    except Exception:  # never let a check break the save that triggered it
        log.exception("fraud check failed")
        return
    owners = people(OWNER, level=Notification.Level.URGENT)
    branch = scope()
    prefix = f"{branch}:" if isinstance(branch, int) else ""  # the same words can be a new warning in another branch
    for f in findings:
        key = "finding:" + hashlib.sha1((prefix + f["text"]).encode()).hexdigest()[:40]
        for owner in owners:
            try:
                with transaction.atomic():
                    _, created = Notification.objects.get_or_create(recipient=owner, key=key, defaults={
                        "level": Notification.Level.URGENT, "title": "Fraud warning", "body": f["text"], "link": "/owner/fraud"})
            except IntegrityError:
                continue
            if created:
                push(owner, "Fraud warning", f["text"], "/owner/fraud", "urgent")
                if owner.is_admin:
                    text_admin(owner, "Fraud warning", f["text"])


def photo_url(field):
    return field.url if field else None
