"""Smart checks: risk scores, unusual entries and debt prediction, worked out from the business's own records.

Nothing is sent anywhere. Each person, school, exam and copier is compared with its own past and with the rest
of the team; anything far from normal is pointed out with the reason in plain words. A score is a reason to
look, not proof.
"""
import math
from collections import defaultdict
from datetime import timedelta
from statistics import median

from django.utils import timezone

from accounts.models import User

from .extras import km_between
from .models import (DebtNote, Expense, Issue, LeftoverCount, Method, Notification, SchoolCheck, SmartFlag, StockCountItem,
                     Visit)
from .services import meter_check, ugx

BASELINE = 120  # days of history recent work is compared with

# The limits the owner can change on Settings (per branch): key -> (label, default, lowest, highest, step, group).
LIMITS = {
    "window_days": ("Days of records looked at", 30, 7, 90, 1, "general"),
    "watch_score": ("Risk score marked Watch from", 30, 5, 95, 1, "general"),
    "high_score": ("Risk score marked High risk from", 60, 10, 100, 1, "general"),
    "candidates_times": ("Flag a sale with more copies than the school's candidates, times this", 1.5, 1, 10, 0.1, "sales"),
    "school_times": ("Flag a sale this many times the school's usual order", 3, 1.5, 20, 0.5, "sales"),
    "seller_times": ("Flag a sale this many times the seller's usual sale", 4, 1.5, 20, 0.5, "sales"),
    "far_km": ("Flag a sale recorded farther than this from the school (km)", 2, 0.2, 50, 0.1, "sales"),
    "late_days": ("Flag a sale entered this many days after it happened", 3, 1, 30, 1, "sales"),
    "night_from": ("Night entries: from this hour", 22, 17, 23, 1, "sales"),
    "night_to": ("Night entries: until this hour", 5, 0, 9, 1, "sales"),
    "cash_days": ("Flag cash held for this many days", 3, 1, 30, 1, "cash"),
    "issue_times": ("Flag copies issued this many times the usual", 3, 1.5, 20, 0.5, "store"),
    "spoilt_times": ("Flag spoilt sheets this many times the usual", 3, 1.5, 20, 0.5, "store"),
    "expense_times": ("Flag an expense this many times the usual for its kind", 3, 1.5, 20, 0.5, "store"),
    "debt_likely": ("Debt marked Likely from (% chance)", 65, 10, 99, 1, "debts"),
    "debt_unlikely": ("Debt marked Unlikely below (% chance)", 35, 1, 90, 1, "debts"),
}
DEFAULTS = {k: v[1] for k, v in LIMITS.items()}


def clean_limits(data):
    """Check limits sent from Settings: (clean dict, errors)."""
    out, errors = {}, {}
    for k, v in (data or {}).items():
        if k not in LIMITS:
            continue
        label, _, lo, hi, step, _g = LIMITS[k]
        if v in (None, ""):
            continue  # back to the default
        try:
            v = float(v)
        except (TypeError, ValueError):
            errors[k] = "Enter a number."
            continue
        if not lo <= v <= hi:
            errors[k] = f"Enter a number from {lo:g} to {hi:g}."
            continue
        out[k] = int(v) if float(step).is_integer() else round(v, 2)
    merged = {**DEFAULTS, **out}
    if merged["watch_score"] >= merged["high_score"]:
        errors["watch_score"] = "Watch must start below High risk."
    if merged["debt_unlikely"] >= merged["debt_likely"]:
        errors["debt_unlikely"] = "Unlikely must be below Likely."
    return out, errors


def limits():
    """The limits of the branch in force, defaults filled in."""
    from .branch_settings import current
    return {**DEFAULTS, **(current().smart or {})}


def km(x):
    return f"{x:g}"


def day(dt):
    return timezone.localtime(dt).date()


def n(x):
    return f"{x:,}"


# ---------- risk scores ----------
def cash_age(collections, handed, end):
    """Days since the oldest cash not yet handed in was collected (first in, first out)."""
    left = handed
    for when, amount in sorted(collections):
        if left >= amount:
            left -= amount
            continue
        return (end - when).days, sum(a for _, a in collections) - handed
    return 0, 0


def sales_risk(L, u, end, team_debt_share, lim):
    start, base_start = end - timedelta(days=lim["window_days"]), end - timedelta(days=BASELINE)
    reasons = []

    def add(points, text):
        if points > 0:
            reasons.append({"points": int(points), "text": text})

    upto = lambda d: d <= end  # noqa: E731
    iss = [x for x in L.issues if x.sales_id == u.id and x.accepted_at and upto(day(x.accepted_at))]
    ret = [x for x in L.returns if x.sales_id == u.id and upto(day(x.created_at))]
    vs = [v for v in L.visits if v.sales_id == u.id and upto(v.date) and upto(day(v.created_at))]
    recent = [v for v in vs if v.date > start]

    # 1. Fewer unsold copies coming back than usual: copies may be sold and not recorded.
    taken = sum(x.qty for x in iss if day(x.accepted_at) > start)
    back = sum(x.qty for x in ret if day(x.created_at) > start)
    b_taken = sum(x.qty for x in iss if base_start < day(x.accepted_at) <= start)
    b_back = sum(x.qty for x in ret if base_start < day(x.created_at) <= start)
    if taken >= 40 and b_taken >= 40 and b_back / b_taken >= 0.08:
        rate, base = back / taken, b_back / b_taken
        if rate < base * 0.4:
            add(min(30, round(30 * (1 - rate / base))),
                f"Returned {n(back)} unsold copies out of {n(taken)} taken in {lim['window_days']} days. Usually about {n(round(base * taken))} come back "
                f"(a sudden drop can mean copies sold but not recorded)")

    # 2. More sales on debt than the rest of the team.
    if len(recent) >= 5:
        on_debt = sum(1 for v in recent if v.paid < L.visit_value(v))
        share = on_debt / len(recent)
        if share >= 0.4 and share > team_debt_share * 1.5:
            add(min(22, round((share - team_debt_share) * 50)),
                f"{on_debt} of {len(recent)} sales in {lim['window_days']} days were on debt. Team average is {round(team_debt_share * len(recent))} of {len(recent)}")

    # 3. Cash kept too long.
    collections = [(v.date, v.paid) for v in vs if v.method == Method.CASH and v.paid] + [
        (day(p.created_at), p.amount) for p in L.payments if p.sales_id == u.id and p.method == Method.CASH and upto(day(p.created_at))]
    handed = sum(c.amount for c in L.cash if c.sales_id == u.id and upto(day(c.created_at)))
    days, held = cash_age(collections, handed, end)
    if days >= lim["cash_days"] and held > 0:
        add(min(20, (days - 2) * 4), f"Holding {ugx(held)} cash, the oldest collected {days} days ago. Cash usually comes in within a day or two")

    # 4. Sales recorded away from the school, or with no location.
    far = [v for v in recent if v.latitude is not None and v.school.latitude is not None
           and km_between(v.latitude, v.longitude, v.school.latitude, v.school.longitude) > lim["far_km"]]
    if far:
        add(min(15, 5 * len(far)), f"{len(far)} sale{'s' if len(far) > 1 else ''} recorded more than {km(lim['far_km'])} km from the school's usual spot")
    no_gps = sum(1 for v in recent if v.latitude is None)
    if len(recent) >= 5 and no_gps / len(recent) >= 0.5:
        add(8, f"{no_gps} of {len(recent)} sales have no location")

    # 5. Sales entered days after they happened.
    late = [v for v in recent if (day(v.created_at) - v.date).days >= lim["late_days"]]
    if late:
        add(min(12, 4 * len(late)), f"{len(late)} sale{'s' if len(late) > 1 else ''} entered {lim['late_days']} or more days after the sale date")

    # 6. Schools say the records are wrong.
    checks = SchoolCheck.objects.filter(visit__sales=u, result=SchoolCheck.Result.MISMATCH, created_at__date__gt=base_start,
                                        created_at__date__lte=end).count()
    if checks:
        add(min(40, 20 * checks), f"{checks} school call{'s' if checks > 1 else ''} did not match what was recorded")
    disputed = sum(1 for v in vs if v.date > base_start and v.confirmation == "disputed")
    if disputed:
        add(min(30, 15 * disputed), f"{disputed} school{'s' if disputed > 1 else ''} disputed the sale by SMS")

    # 7. Counts of copies received that did not match the store's.
    tries = sum(1 for x in L.issues if x.sales_id == u.id and x.count_tries > 1 and start < day(x.created_at) <= end)
    if tries:
        add(min(15, 5 * tries), f"Count of copies received didn't match the store's {tries} time{'s' if tries > 1 else ''}")

    # 8. Sales cancelled.
    cancelled = Visit.all_objects.filter(sales=u, cancelled_at__date__gt=start, cancelled_at__date__lte=end).count()
    if cancelled >= 2:
        add(min(15, 5 * cancelled), f"{cancelled} sales cancelled in {lim['window_days']} days")

    value = sum(L.visit_value(v) for v in recent)
    return reasons, f"{n(sum(v.copies for v in recent))} copies sold · {ugx(value)} in {lim['window_days']} days"


def store_risk(L, u, end, lim):
    start = end - timedelta(days=60)
    reasons = []
    short = sum(i.expected - i.counted for i in StockCountItem.objects.filter(
        count__created_at__date__gt=start, count__created_at__date__lte=end, count__cancelled_at__isnull=True) if i.counted < i.expected)
    if short > 0:
        reasons.append({"points": min(35, 5 + short), "text": f"Surprise counts found {n(short)} copies short in 60 days"})
    left_short = sum(c.expected - c.counted for c in LeftoverCount.objects.filter(created_at__date__gt=start, created_at__date__lte=end)
                     if c.counted < c.expected)
    if left_short > 0:
        reasons.append({"points": min(30, 5 + left_short), "text": f"Copies left at closing were {n(left_short)} fewer than the records"})
    collections = [(day(c.created_at), c.amount) for c in L.cash if c.created_by_id == u.id and day(c.created_at) <= end]
    handed = sum(h.amount for h in L.handovers if h.created_by_id == u.id and day(h.created_at) <= end)
    days, held = cash_age(collections, handed, end)
    if days >= lim["cash_days"] and held > 0:
        reasons.append({"points": min(20, (days - 2) * 4), "text": f"Holding {ugx(held)} cash, the oldest received {days} days ago"})
    fewer = sum(1 for x in L.issues if x.created_by_id == u.id and x.sales_count is not None and x.sales_count < x.qty
                and start < day(x.created_at) <= end)
    if fewer:
        reasons.append({"points": min(12, 4 * fewer), "text": f"Sales people counted fewer copies than were issued {fewer} time{'s' if fewer > 1 else ''}"})
    received = sum(a for _, a in collections if _ > end - timedelta(days=lim["window_days"]))
    return reasons, f"Received {ugx(received)} cash in {lim['window_days']} days"


def printer_risk(L, u, end, lim):
    start = end - timedelta(days=lim["window_days"])
    runs = [r for r in L.prints if r.created_by_id == u.id and r.done_at and day(r.done_at) <= end]
    recent = [r for r in runs if day(r.done_at) > start]
    reasons = []
    bad = [r for r in recent if r.exam_id in L.exams and meter_check(L.exams[r.exam_id], r)["level"] == "bad"]
    if bad:
        names = ", ".join(sorted({L.exams[r.exam_id].name for r in bad})[:3])
        reasons.append({"points": min(50, 25 * len(bad)), "text": f"Copier meter didn't match the copies posted for {names}"})
    old = [r for r in runs if day(r.done_at) <= start and r.qty]
    rq, oq = sum(r.qty or 0 for r in recent), sum(r.qty for r in old)
    if rq >= 100 and oq >= 100:
        rate, base = sum(r.spoilt for r in recent) / rq, sum(r.spoilt for r in old) / oq
        if rate >= 0.05 and rate > base * 2:
            reasons.append({"points": 12, "text": f"Spoilt {rate:.0%} of sheets in {lim['window_days']} days. Usually {base:.0%}"})
    return reasons, f"Printed {n(rq)} copies in {lim['window_days']} days"


def risk_scores(L, end=None):
    end = end or timezone.localdate()
    lim = limits()
    start = end - timedelta(days=lim["window_days"])
    recent = [v for v in L.visits if start < v.date <= end and day(v.created_at) <= end]
    team_debt_share = (sum(1 for v in recent if v.paid < L.visit_value(v)) / len(recent)) if recent else 0
    out = []
    for u in L.staff(User.Role.SALES) + L.staff(User.Role.STORE) + L.staff(User.Role.PRINTER):
        if u.role == User.Role.SALES:
            reasons, summary = sales_risk(L, u, end, team_debt_share, lim)
        elif u.role == User.Role.STORE:
            reasons, summary = store_risk(L, u, end, lim)
        else:
            reasons, summary = printer_risk(L, u, end, lim)
        reasons.sort(key=lambda r: -r["points"])
        score = min(100, sum(r["points"] for r in reasons))
        out.append({"user_id": u.id, "name": u.display_name, "role": u.get_role_display(), "score": score,
                    "level": "high" if score >= lim["high_score"] else "watch" if score >= lim["watch_score"] else "low", "reasons": reasons, "summary": summary})
    return out


# ---------- unusual entries ----------
def unusual_entries(L, end=None, include_dismissed=False):
    end = end or timezone.localdate()
    lim = limits()
    start = end - timedelta(days=lim["window_days"])
    out = []

    def flag(key, at, kind, who, text, usual, times=None, level="warn", link="/owner/fraud"):
        out.append({"key": key, "at": at, "kind": kind, "who": who, "text": text, "usual": usual,
                    "times": round(times, 1) if times else None, "level": level, "link": link})

    by_school, by_seller = defaultdict(list), defaultdict(list)
    for v in L.visits:
        by_school[v.school_id].append(v)
        by_seller[v.sales_id].append(v)
    for v in L.visits:
        if not (start < v.date <= end):
            continue
        who, link = L.name(v.sales_id), f"/debts/{v.school_id}"
        what = f"{v.school.name} bought {n(v.copies)} copies of {v.exam.name}"
        others = [x.copies for x in by_school[v.school_id] if x.id != v.id]
        cand = v.school.candidates
        if cand and v.copies > cand * lim["candidates_times"] and v.copies - cand >= 20:
            flag(f"visit-cand-{v.id}", v.created_at, "Sale", who, what, f"the school has {n(cand)} candidates", v.copies / cand, "bad", link)
        elif len(others) >= 2 and median(others) > 0 and v.copies >= lim["school_times"] * median(others) and v.copies - median(others) >= 30:
            m = median(others)
            flag(f"visit-school-{v.id}", v.created_at, "Sale", who, what, f"about {n(round(m))} copies per order", v.copies / m,
                 "bad" if v.copies >= 5 * m else "warn", link)
        else:
            mine = [x.copies for x in by_seller[v.sales_id] if x.id != v.id]
            if len(mine) >= 5 and median(mine) > 0 and v.copies >= lim["seller_times"] * median(mine) and v.copies - median(mine) >= 40:
                m = median(mine)
                flag(f"visit-seller-{v.id}", v.created_at, "Sale", who, what, f"{who} usually sells about {n(round(m))} copies a time", v.copies / m,
                     link=link)
        if v.latitude is not None and v.school.latitude is not None:
            dist = km_between(v.latitude, v.longitude, v.school.latitude, v.school.longitude)
            if dist > lim["far_km"]:
                flag(f"visit-far-{v.id}", v.created_at, "Location", who, f"Sale to {v.school.name} recorded {dist:.1f} km from the school",
                     "recorded at the school", None, "bad" if dist > max(10, 5 * lim["far_km"]) else "warn", link)
        late = (day(v.created_at) - v.date).days
        if late >= lim["late_days"]:
            flag(f"visit-late-{v.id}", v.created_at, "Sale", who, f"Sale to {v.school.name} dated {v.date:%d %b} was entered {late} days later",
                 "entered the same day", None, "warn", link)
        hour = timezone.localtime(v.created_at).hour
        if (hour >= lim["night_from"] or hour < lim["night_to"]) if lim["night_from"] > lim["night_to"] else lim["night_from"] <= hour < lim["night_to"]:
            flag(f"visit-night-{v.id}", v.created_at, "Sale", who,
                 f"Sale to {v.school.name} entered at {timezone.localtime(v.created_at):%H:%M}", "entered during the day", None, "warn", link)

    by_printer = defaultdict(list)
    for r in L.prints:
        if r.done_at and r.qty:
            by_printer[r.created_by_id].append(r)
    for r in L.prints:
        if not r.done_at or not (start < day(r.done_at) <= end) or r.exam_id not in L.exams:
            continue
        exam, who = L.exams[r.exam_id], L.name(r.created_by_id)
        m = meter_check(exam, r)
        if m["level"] == "bad":
            flag(f"meter-{r.id}", r.done_at, "Copier meter", who,
                 f"{exam.name}: {n(r.meter_pages)} copier pages for {n(r.qty)} copies ({m['per_copy']} pages per copy)",
                 "a whole number of pages per copy", None, "bad")
        others = [x.spoilt / x.qty for x in by_printer[r.created_by_id] if x.id != r.id]
        if r.qty and len(others) >= 3 and r.spoilt >= 20:
            base = median(others)
            rate = r.spoilt / r.qty
            if base > 0 and rate >= lim["spoilt_times"] * base:
                flag(f"spoilt-{r.id}", r.done_at, "Printing", who, f"{exam.name}: {n(r.spoilt)} spoilt sheets for {n(r.qty)} copies",
                     f"about {n(round(base * r.qty))} spoilt", rate / base)

    by_person = defaultdict(list)
    for x in L.issues:
        by_person[x.sales_id].append(x)
    for x in L.issues:
        if not (start < day(x.created_at) <= end):
            continue
        others = [y.qty for y in by_person[x.sales_id] if y.id != x.id]
        if len(others) >= 3 and median(others) > 0 and x.qty >= lim["issue_times"] * median(others) and x.qty - median(others) >= 50:
            m = median(others)
            exam = L.exams.get(x.exam_id)
            flag(f"issue-{x.id}", x.created_at, "Copies issued", L.name(x.created_by_id),
                 f"{n(x.qty)} copies of {exam.name if exam else 'an exam'} issued to {L.name(x.sales_id)}", f"about {n(round(m))} a time",
                 x.qty / m, link="/store")

    expenses = list(Expense.objects.all())
    by_cat = defaultdict(list)
    for e in expenses:
        by_cat[e.category].append(e)
    for e in expenses:
        if not (start < e.date <= end):
            continue
        others = [y.amount for y in by_cat[e.category] if y.id != e.id]
        if len(others) >= 3 and median(others) > 0 and e.amount >= lim["expense_times"] * median(others):
            m = median(others)
            flag(f"expense-{e.id}", e.created_at, "Expense", L.name(e.created_by_id), f"{e.get_category_display()}: {ugx(e.amount)}"
                 + (f" ({e.note})" if e.note else ""), f"about {ugx(round(m))}", e.amount / m, link="/owner/reports")

    if not include_dismissed:
        gone = set(SmartFlag.objects.filter(key__in=[f["key"] for f in out]).values_list("key", flat=True))
        out = [f for f in out if f["key"] not in gone]
    out.sort(key=lambda f: (f["level"] != "bad", -(f["at"].timestamp())))
    return out


# ---------- debt prediction ----------
def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def debt_predictions(L, today=None):
    """Chance each school that owes pays within 30 days, from its own payment history and promises."""
    today = today or timezone.localdate()
    lim = limits()
    pays = defaultdict(list)
    for p in L.payments:
        pays[p.visit_id].append(p)
    by_school = defaultdict(list)
    for v in L.visits:
        by_school[v.school_id].append(v)
    notes = defaultdict(list)
    for d in DebtNote.objects.filter(promised_date__isnull=False).order_by("created_at"):
        notes[d.school_id].append(d)
    mismatch = set(SchoolCheck.objects.filter(result=SchoolCheck.Result.MISMATCH).values_list("school_id", flat=True))
    out = []
    for sid, vs in by_school.items():
        owing = [v for v in vs if L.visit_debt(v) > 0]
        if not owing:
            continue
        school = owing[0].school
        owed = sum(L.visit_debt(v) for v in owing)
        value = sum(L.visit_value(v) for v in owing)
        age = max((today - v.date).days for v in owing)
        why, x = [], 1.0

        # How long this school took to pay off earlier sales on debt.
        settled = [v for v in vs if v not in owing and v.paid < L.visit_value(v) and pays[v.id]]
        took = [(day(max(p.created_at for p in pays[v.id])) - v.date).days for v in settled]
        usual = median(took) if took else None
        if usual is not None:
            over = age - usual
            x -= 0.04 * max(0, over)
            x += min(1.2, 0.4 * len(settled)) if usual <= 45 else 0.3
            weeks = max(1, round(usual / 7))
            why.append(f"Paid off {len(settled)} earlier debt{'s' if len(settled) > 1 else ''}, usually about {weeks} week{'s' if weeks > 1 else ''} after delivery")
            if over > 7:
                why.append(f"Now {over} days later than it usually pays")
        else:
            x -= 0.03 * max(0, age - 21)
            if not any(v for v in vs if v not in owing):
                why.append("First time buying from us on debt")
        why.insert(0, f"Oldest unpaid sale is {age} days old")

        paid_part = (value - owed) / value if value else 0
        if paid_part > 0:
            x += 1.2 * paid_part
            why.append(f"Paid part already ({paid_part:.0%})")
        visit_ids = {v.id for v in vs}
        last_pay = max((day(p.created_at) for p in L.payments if p.visit_id in visit_ids), default=None)
        if last_pay and (today - last_pay).days <= 14:
            x += 0.7
            why.append(f"Paid something on {last_pay:%d %b}")

        kept = broken = 0
        pending = None
        for d in notes.get(sid, []):
            if d.promised_date >= today:
                pending = d
                continue
            paid = sum(p.amount for p in L.payments if p.visit_id in visit_ids and d.created_at <= p.created_at
                       and day(p.created_at) <= d.promised_date + timedelta(days=3))
            if paid >= (d.promised_amount or 1):
                kept += 1
            else:
                broken += 1
        if broken:
            x -= 0.9 * min(broken, 3)
            why.append(f"Broke {broken} payment promise{'s' if broken > 1 else ''}")
        if kept:
            x += 0.4 * min(kept, 2)
            why.append(f"Kept {kept} promise{'s' if kept > 1 else ''}")
        if pending:
            x += 0.8
            why.append(f"Promised to pay by {pending.promised_date:%d %b}")
        if sid in mismatch or any(v.confirmation == "disputed" for v in owing):
            x -= 1.0
            why.append("The school disputed what was recorded")

        chance = max(3, min(97, round(100 * sigmoid(x))))
        level = "good" if chance >= lim["debt_likely"] else "warn" if chance >= lim["debt_unlikely"] else "bad"
        if pending:
            action = f"Wait: promised {pending.promised_date:%d %b}"
        elif level == "bad":
            action = "Owner to call or visit" if age > 45 else "Call the school this week"
        elif level == "warn":
            action = "Send WhatsApp reminder"
        else:
            action = "Remind on the due date"
        out.append({"school_id": sid, "school": school.name, "phone": school.phone, "owes": owed, "days": age, "chance": chance,
                    "level": level, "why": why[:4], "action": action,
                    "sellers": ", ".join(sorted({L.name(v.sales_id) for v in owing}))})
    out.sort(key=lambda r: (r["chance"], -r["owes"]))
    return out


# ---------- everything for the screen ----------
def smart_for_screen(today=None):
    """Smart checks for the branch in force; looking at all branches, each branch with its own limits."""
    from accounts.models import Branch

    from .branching import ALL, scope, use_branch
    from .services import Ledger
    ids = list(Branch.objects.filter(is_active=True).values_list("id", flat=True)) if scope() == ALL else []
    if not ids:
        return smart_summary(Ledger(), today)
    parts = []
    for b in ids:
        with use_branch(b):
            parts.append(smart_summary(Ledger(), today))
    out = {"risk": [], "unusual": [], "debts": [], "data_days": max(p["data_days"] for p in parts),
           "totals": {k: sum(p["totals"][k] for p in parts) for k in parts[0]["totals"]}}
    for p in parts:
        for k in ("risk", "unusual", "debts"):
            out[k] += p[k]
    out["risk"].sort(key=lambda r: -r["score"])
    out["unusual"].sort(key=lambda f: (f["level"] != "bad", -(f["at"].timestamp())))
    out["debts"].sort(key=lambda r: (r["chance"], -r["owes"]))
    return out


def smart_summary(L, today=None):
    today = today or timezone.localdate()
    risk = risk_scores(L, today)
    before = {r["user_id"]: r["score"] for r in risk_scores(L, today - timedelta(days=7))}
    for r in risk:
        r["last_week"] = before.get(r["user_id"])
    risk.sort(key=lambda r: -r["score"])
    unusual = unusual_entries(L, today)
    debts = debt_predictions(L, today)
    first = min((v.date for v in L.visits), default=today)
    week_ago = timezone.now() - timedelta(days=7)
    return {"risk": risk, "unusual": unusual, "debts": debts, "data_days": (today - first).days,
            "totals": {"owed": sum(d["owes"] for d in debts), "likely": sum(round(d["owes"] * d["chance"] / 100) for d in debts),
                       "doubtful": sum(d["owes"] for d in debts if d["level"] == "bad"),
                       "unusual_week": sum(1 for u in unusual if u["at"] >= week_ago),
                       "high_risk": sum(1 for r in risk if r["level"] == "high")}}


def smart_alerts(L, owners, tell, today=None):
    """Tell the branch's owner about new serious unusual entries and anyone who became high risk (once each)."""
    today = today or timezone.localdate()
    sent = 0
    for f in unusual_entries(L, today):
        if f["level"] != "bad":
            continue
        tell(owners, f"Unusual: {f['text']}", f"{f['kind']} by {f['who']}. Usual: {f['usual']}. Open Smart checks to look or mark it fine.",
             "/owner/smart", Notification.Level.ACTION, key=f"smart-{f['key']}"[:64], automatic=True)
        sent += 1
    week = today.isocalendar()
    for r in risk_scores(L, today):
        if r["level"] == "high":
            top = r["reasons"][0]["text"] if r["reasons"] else ""
            tell(owners, f"{r['name']} is high risk ({r['score']}/100)", f"{top}. Open Smart checks for all the reasons.",
                 "/owner/smart", Notification.Level.ACTION, key=f"smart-risk-{r['user_id']}-{week[0]}-{week[1]}", automatic=True)
            sent += 1
    return sent
