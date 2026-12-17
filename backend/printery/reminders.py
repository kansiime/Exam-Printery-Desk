"""Automatic reminders for work that is stuck or forgotten.

Each reminder has a fixed key, so a person is reminded once per stage (or once
per day for daily ones) however often this runs. It runs every few minutes
while anyone has the app open (see maybe_run), and can also be run by a
scheduler with `python manage.py run_reminders`.
"""
import logging
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from accounts.models import Branch, User

from .branching import ALL, use_branch
from .models import CashHandover, CopyRequest, DayClose, DebtNote, ExamSeries, Notification, OwnerHandover
from .notify import OWNER, SALES, STORE, people, tell
from .services import Ledger, ugx
from .whatsapp import send_debt_reminder, whatsapp_enabled

log = logging.getLogger(__name__)
H = timedelta(hours=1)
ACTION, URGENT = Notification.Level.ACTION, Notification.Level.URGENT

# How long before each reminder goes out.
PRINT_POST_REMIND, PRINT_POST_OWNER = 3 * H, 6 * H
COUNT_REMIND, COUNT_OWNER = 24 * H, 48 * H
ACCEPT_REMIND, ACCEPT_OWNER = 24 * H, 48 * H
CASH_HELD = 48 * H
COPY_REQUEST_REMIND = 24 * H
DAY_CLOSE_HOUR, DAY_CLOSE_OWNER_HOUR = 19, 21  # Kampala time


def hours(td):
    return int(td.total_seconds() // 3600)


def debtors(L, today):
    """Schools that owe money, with the date to chase (latest promise, else earliest due date)."""
    by_school = {}
    for v in L.visits:
        d = L.visit_debt(v)
        if d <= 0:
            continue
        row = by_school.setdefault(v.school_id, {"school": v.school, "owed": 0, "dues": [], "seller_ids": set()})
        row["owed"] += d
        row["seller_ids"].add(v.sales_id)
        if v.due:
            row["dues"].append(v.due)
    notes = {}
    for n in DebtNote.objects.filter(school_id__in=by_school.keys()).order_by("created_at"):
        notes.setdefault(n.school_id, []).append(n)
    out = []
    for sid, row in by_school.items():
        promises = [n for n in notes.get(sid, []) if n.promised_date]
        latest = promises[-1] if promises else None
        due = latest.promised_date if latest else (min(row["dues"]) if row["dues"] else None)
        broken, broken_id = "", None
        if latest and latest.promised_date < today and latest.promised_amount:
            school_visits = {v.id for v in L.visits if v.school_id == sid}
            paid_since = sum(p.amount for p in L.payments if p.visit_id in school_visits and p.created_at >= latest.created_at)
            if paid_since < latest.promised_amount:
                broken = (f"Promised UGX {latest.promised_amount:,} by {latest.promised_date:%d %b} (noted by {L.name(latest.created_by_id)}); "
                          f"paid UGX {paid_since:,} since. Still owes {ugx(row['owed'])}.")
                broken_id = latest.id
        out.append({"school": row["school"], "owed": row["owed"], "due": due, "promise": latest, "broken": broken, "broken_id": broken_id,
                    "sellers": [L.users[i] for i in row["seller_ids"] if i in L.users]})
    return out


def run_reminders(now=None):
    """Each branch on its own: its people are reminded, and its manager (or the super admin) told."""
    ids = list(Branch.objects.filter(is_active=True).values_list("id", flat=True)) or [ALL]
    sent = 0
    for b in ids:
        with use_branch(b):
            sent += branch_reminders(now)
    return sent


def branch_reminders(now=None):
    now = now or timezone.now()
    local = timezone.localtime(now)
    today = local.date()
    L = Ledger()
    owners = people(OWNER)
    owners_urgent = people(OWNER, level=URGENT)  # urgent ones reach the super admin too
    store = people(STORE)
    sent = 0

    def send(recipients, title, body, link, level, key):
        nonlocal sent
        if level == URGENT and any(u in owners for u in recipients):
            recipients = list(recipients) + owners_urgent
        tell(recipients, title, body, link, level, key=key, automatic=True)
        sent += 1

    # 1. Printing started but not posted
    for p in L.prints:
        if p.done_at or p.exam_id not in L.exams:
            continue
        exam, age = L.exams[p.exam_id], now - p.started_at
        if age > PRINT_POST_REMIND and p.created_by_id:
            send([L.users[p.created_by_id]], f"Post the count for {exam.name}",
                 f"You started printing {hours(age)} hours ago. Tap “Post printed and send to store” so the store can count it.",
                 "/print", ACTION, f"rem:print:{p.id}:1")
        if age > PRINT_POST_OWNER:
            send(owners, f"{exam.name}: printing not posted after {hours(age)} hours",
                 f"{L.name(p.created_by_id)} started" + (f" at meter {p.meter_before:,}" if p.meter_before is not None else "") + f" but has not posted the count.",
                 "/print", URGENT, f"rem:print:{p.id}:2")

    # 2. Printed but not counted by the store
    for exam in L.exams.values():
        p, r = L.print_for(exam.id), L.receipt_for(exam.id)
        if not p or r or exam.closed_at:
            continue
        age = now - p.done_at
        if age > COUNT_REMIND:
            send(store, f"Count {exam.name}", f"It was printed {hours(age)} hours ago and is waiting for you to fold and count.",
                 "/store", ACTION, f"rem:count:{p.id}:1")
        if age > COUNT_OWNER:
            send(owners, f"{exam.name}: printed but not counted after {hours(age)} hours", "The store has not confirmed its count.",
                 "/store", URGENT, f"rem:count:{p.id}:2")

    # 3. Issued copies not accepted
    for x in L.issues:
        if x.accepted_at:
            continue
        age, exam = now - x.created_at, L.exams.get(x.exam_id)
        name = exam.name if exam else "an exam"
        if age > ACCEPT_REMIND:
            send([L.users[x.sales_id]], f"Count and accept your copies of {name}",
                 "Count them and enter how many you received on your field screen.",
                 "/field/copies", ACTION, f"rem:issue:{x.id}:1")
        if age > ACCEPT_OWNER:
            recipients = owners + ([L.users[x.created_by_id]] if x.created_by_id in L.users else [])
            send(recipients, f"{L.name(x.sales_id)} has not accepted {x.qty:,} copies of {name}",
                 f"Issued {hours(age)} hours ago.", "/store/issue", URGENT, f"rem:issue:{x.id}:2")

    # 4. Cash held too long (sales people and store keepers), once a day
    for u in L.sales_people():
        st = L.sales_stats(u.id)
        if st["cash_held"] <= 0:
            continue
        last = CashHandover.objects.filter(sales=u).order_by("-created_at").values_list("created_at", flat=True).first()
        since = last or min([v.created_at for v in L.visits if v.sales_id == u.id and v.paid] or [now])
        if now - since > CASH_HELD:
            send([u] + owners, f"{u.display_name} is holding {ugx(st['cash_held'])} cash",
                 f"No cash handed to the store for {hours(now - since) // 24} days. Hand it in today.",
                 "/cash", URGENT, f"rem:cash:{u.id}:{today}")
    for k in L.staff(User.Role.STORE):
        held = L.store_cash(k.id)["held"]
        if held <= 0:
            continue
        last = OwnerHandover.objects.filter(created_by=k).order_by("-created_at").values_list("created_at", flat=True).first()
        since = last or min([c.created_at for c in L.cash if c.created_by_id == k.id] or [now])
        if now - since > CASH_HELD:
            send([k] + owners, f"{k.display_name} is holding {ugx(held)} store cash",
                 f"Nothing handed to the owner for {hours(now - since) // 24} days.", "/cash", URGENT, f"rem:storecash:{k.id}:{today}")

    # 5. Debts: follow the school's latest promise (or the sale's due date). WhatsApp the school
    #    2 days before, when it is missed, then weekly; tell the sales person and owner.
    week = today.strftime("%G-%V")
    for row in debtors(L, today):
        school, owed, due, sellers = row["school"], row["owed"], row["due"], row["sellers"]
        if not due:
            continue
        if 0 <= (due - today).days <= 2:
            send_debt_reminder(school, owed, due, "before_due", key=f"wa:{school.id}:before:{due}")
            send(sellers, f"{school.name}: UGX {owed:,} due {due:%d %b}",
                 "A friendly reminder " + ("was sent to the school on WhatsApp." if whatsapp_enabled() and school.phone else "is ready: tap “Remind on WhatsApp” on Debts."),
                 "/debts", ACTION, f"rem:due-soon:{school.id}:{due}")
        elif due < today:
            send_debt_reminder(school, owed, due, "overdue" if (today - due).days < 7 else "weekly", key=f"wa:{school.id}:overdue:{due}:{week}")
            send(sellers + owners, f"{school.name} owes {ugx(owed)}: payment overdue",
                 f"Promised by {due:%d %b}. {school.contact} {school.phone}".strip() + (" WhatsApp reminder sent." if whatsapp_enabled() and school.phone else ""),
                 "/debts", ACTION, f"rem:due:{school.id}:{due}:{week}")
        if row["broken"]:
            send(sellers + owners, f"{school.name} broke its promise to pay", row["broken"], "/debts", URGENT, f"rem:broken:{row['broken_id']}")

    # 6. End-of-day close not done
    if local.hour >= DAY_CLOSE_HOUR:
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        closed = set(DayClose.objects.filter(date=today).values_list("sales_id", flat=True))
        for u in L.sales_people():
            active = any(v.sales_id == u.id and v.created_at >= start for v in L.visits) or \
                any(x.sales_id == u.id and x.created_at >= start for x in L.issues) or L.sales_stats(u.id)["holding"] > 0
            if not active or u.id in closed:
                continue
            send([u], "Close your day", "Count the copies and cash you have and tap “Close my day” on your field screen.",
                 "/field", ACTION, f"rem:close:{u.id}:{today}")
            if local.hour >= DAY_CLOSE_OWNER_HOUR:
                send(owners, f"{u.display_name} has not closed the day", "Their copies and cash for today are not confirmed.",
                     "/owner", ACTION, f"rem:close-owner:{u.id}:{today}")

    # 7. Exams long past their date with copies still out
    for exam in L.exams.values():
        if exam.closed_at or exam.series_id or not exam.exam_date or exam.exam_date > today - timedelta(days=7):
            continue  # term exams close as a whole (8)
        st = L.exam_stats(exam)
        if st["with_sales"] > 0 or st["in_store"] > 0:
            send(owners, f"Close {exam.name}?", f"The exam was on {exam.exam_date:%d %b}. {st['in_store']:,} copies in store, "
                 f"{st['with_sales']:,} with sales people. Collect them, then close the exam to lock its records.",
                 "/owner", ACTION, f"rem:examclose:{exam.id}")

    # 8. Term exams: past their date and not closing yet; closing but stuck for a day or more (daily, saying what is left)
    from .term_close import term_check
    for series in ExamSeries.objects.filter(closed_at__isnull=True):
        if not series.closing_started_at:
            if series.exam_date and series.exam_date <= today - timedelta(days=14):
                send(owners, f"Close {series.title}?", f"The exam was on {series.exam_date:%d %b}. Start closing on the Term exams screen "
                     "so every copy and every shilling is accounted for.", "/owner/series?tab=exams", ACTION, f"rem:termclose:{series.id}")
            continue
        if now - series.closing_started_at < 24 * H:
            continue
        check = term_check(series, L)
        if check["blockers"]:
            todo = "; ".join(f"{b['what']} ({b['who']})" for b in check["blockers"][:3])
            more = len(check["blockers"]) - 3
            send(owners, f"{series.title} is still not closed", todo + (f"; and {more} more." if more > 0 else "."),
                 "/owner/series?tab=exams", ACTION, f"rem:termclosing:{series.id}:{today}")
            if any("final count" in b["what"] for b in check["blockers"]):
                send(store, f"Final count for {series.title} is not finished", "Count the copies left of each class on the Store screen.",
                     "/store", ACTION, f"rem:termcount:{series.id}:{today}")
        else:
            send(owners, f"{series.title} is ready to close", "Everything is accounted for. Close it on the Term exams screen.",
                 "/owner/series?tab=exams", ACTION, f"rem:termready:{series.id}")

    # 9. Requests for more copies waiting a day: schools are waiting for an answer
    from .copy_requests import class_name
    for r in CopyRequest.objects.filter(status=CopyRequest.Status.PENDING).select_related("exam", "exam__series", "created_by"):
        age = now - r.created_at
        if age > COPY_REQUEST_REMIND:
            send(owners, f"{r.created_by.display_name if r.created_by else 'Someone'} is waiting: {r.qty:,} more copies of {class_name(r.exam)}",
                 f"Asked {hours(age)} hours ago" + (f" for {r.schools}" if r.schools else "") + ". Approve it or turn it down on Overview.",
                 "/owner#requests", ACTION, f"rem:copyreq:{r.id}")

    # 10. Smart checks: new serious unusual entries, and anyone who became high risk (each once)
    if owners:
        from .smart import smart_alerts
        try:
            sent += smart_alerts(L, owners, tell, today)
        except Exception:
            log.exception("smart checks failed")
    return sent


def maybe_run(every_seconds=300):
    """Run at most every few minutes, triggered by people using the app (works without a scheduler)."""
    if cache.get("reminders-ran"):
        return
    cache.set("reminders-ran", True, every_seconds)
    try:
        run_reminders()
    except Exception:
        log.exception("reminders failed")
