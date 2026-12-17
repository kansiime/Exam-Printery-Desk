"""Data model for the printery.

Stock moves through: Exam (print order) -> PrintRun (printer) -> StoreReceipt
(store keeper folds and counts) -> Issue (store gives a sales person copies)
-> Visit (sale to a school) / Return (unsold copies back to the store).

Money moves through: Visit.paid / Payment -> CashHandover (sales person to
store keeper) -> OwnerHandover (store keeper to owner, confirmed by owner).
Mobile money goes straight to the business number and is matched against
MomoLine rows from the owner's statement.

Every record belongs to one branch (see branching.py): `objects` shows only the branch the
signed-in person works in, and new records are saved into it.

Nothing is deleted. Business records are cancelled with a reason
(Cancellable) and every change is kept by django-simple-history.
"""
import uuid

from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from .branching import BranchManager, new_branch_id

USER = settings.AUTH_USER_MODEL


class ActiveManager(BranchManager):
    def get_queryset(self):
        return super().get_queryset().filter(cancelled_at__isnull=True)


class Base(models.Model):
    branch = models.ForeignKey("accounts.Branch", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    objects = BranchManager()  # this branch only
    unscoped = models.Manager()  # every branch: for related lookups and saving

    # A record made for another record (a payment for a sale, a check for a school) joins its branch.
    PARENTS = ("visit", "exam", "school", "count")

    class Meta:
        abstract = True
        ordering = ["-created_at"]
        default_manager_name = "objects"
        base_manager_name = "unscoped"

    def save(self, *args, **kwargs):
        if self._state.adding and self.branch_id is None:
            self.branch_id = self.parent_branch_id() or new_branch_id()
        super().save(*args, **kwargs)

    def parent_branch_id(self):
        for name in self.PARENTS:
            try:
                field = self._meta.get_field(name)
            except Exception:
                continue
            if field.is_relation and getattr(self, field.attname, None):
                return getattr(getattr(self, name), "branch_id", None)
        return None


class Cancellable(Base):
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    cancel_reason = models.CharField(max_length=300, blank=True)

    objects = ActiveManager()  # this branch, not cancelled
    all_objects = BranchManager()  # this branch, cancelled too

    class Meta(Base.Meta):
        abstract = True


class Level(models.TextChoices):
    """School classes, in order. Baby class to P.3 share one price, P.4 to P.7 another."""

    BABY = "B", "Baby class"
    MIDDLE = "M", "Middle class"
    TOP = "T", "Top class"
    P1 = "P1", "P.1"
    P2 = "P2", "P.2"
    P3 = "P3", "P.3"
    P4 = "P4", "P.4"
    P5 = "P5", "P.5"
    P6 = "P6", "P.6"
    P7 = "P7", "P.7"


LEVELS = [c[0] for c in Level.choices]
LOWER_LEVELS = {"B", "M", "T", "P1", "P2", "P3"}  # priced at the lower (Baby to P.3) price


class ExamSeries(Cancellable):
    """One round of term exams, e.g. BOT Term 1 2027: a print order for each class, and any extra
    orders during that round. Classes Baby to P.3 have one price, P.4 to P.7 another."""

    class Kind(models.TextChoices):
        BOT = "BOT", "Beginning of Term"
        MOT = "MOT", "Mid of Term"
        EOT = "EOT", "End of Term"
        OTHER = "OTH", "Other exam"  # mocks, weekly tests, revision papers during the term, often for P.6 and P.7

    kind = models.CharField(max_length=3, choices=Kind.choices)
    name = models.CharField(max_length=80, blank=True, help_text="For other exams: its name, e.g. Mock 1, Weekly test 3")
    term = models.PositiveSmallIntegerField(choices=[(1, "Term 1"), (2, "Term 2"), (3, "Term 3")])
    year = models.PositiveSmallIntegerField()
    lower_price = models.PositiveIntegerField(help_text="Price per copy for Baby class to P.3 (UGX)")
    upper_price = models.PositiveIntegerField(help_text="Price per copy for P.4 to P.7 (UGX)")
    exam_date = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    # Close of term: closing starts (store does a final blind count, sales people return copies and cash),
    # then the exam closes once every copy and every shilling is accounted for.
    closing_started_at = models.DateTimeField(null=True, blank=True)
    closing_started_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    close_note = models.TextField(blank=True, help_text="Why any gaps were accepted, or why it was reopened")
    close_report = models.JSONField(default=dict, blank=True, help_text="The close-of-term check as it stood when closed")
    history = HistoricalRecords()

    @property
    def title(self):
        if self.kind == self.Kind.OTHER:
            return f"{self.name or 'Other exam'} Term {self.term} {self.year}"
        return f"{self.kind} Term {self.term} {self.year}"

    def price_for(self, level):
        return self.lower_price if level in LOWER_LEVELS else self.upper_price

    def __str__(self):
        return self.title


class SchoolTerm(Base):
    """The dates of a school term, so printing that isn't a term exam (other print orders, other copier
    jobs) can be counted in the term it happened. Without dates set, Term 1 is January–April,
    Term 2 May–August and Term 3 September–December."""

    year = models.PositiveSmallIntegerField()
    term = models.PositiveSmallIntegerField(choices=[(1, "Term 1"), (2, "Term 2"), (3, "Term 3")])
    starts = models.DateField()
    ends = models.DateField()
    history = HistoricalRecords()

    class Meta(Base.Meta):
        ordering = ["-year", "-term"]


class Exam(Cancellable):
    """A print order posted by the owner: one class of a term exam, or any other exam."""

    name = models.CharField(max_length=200)
    ordered_qty = models.PositiveIntegerField()
    price = models.PositiveIntegerField(help_text="Selling price per copy in UGX")
    pages = models.PositiveIntegerField(null=True, blank=True,
                                        help_text="Printed pages per copy. No longer asked: the meter check works it out (see meter_check)")
    sides = models.PositiveSmallIntegerField(default=1, choices=[(1, "One side"), (2, "Both sides")])
    numbered = models.BooleanField(default=False, help_text="Copies carry serial numbers")
    note = models.CharField(max_length=300, blank=True)
    exam_date = models.DateField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True, help_text="Closed exams are locked: no more printing, issuing or selling")
    closed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    series = models.ForeignKey(ExamSeries, on_delete=models.PROTECT, null=True, blank=True, related_name="exams")
    level = models.CharField(max_length=2, choices=Level.choices, blank=True)
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    order_no = models.PositiveSmallIntegerField(default=1, help_text="1 for the first order of a term exam, 2, 3… for extra orders")
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False,
                                 help_text="Random code in the QR links on copies, so they don't show the exam's number")
    history = HistoricalRecords()

    PARENTS = ("series",)

    def __str__(self):
        return self.name


class PrintRun(Cancellable):
    """One printing of an exam, with copier meter readings and photos."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="print_runs")
    machine = models.CharField(max_length=60, default="Main copier")
    meter_before = models.PositiveIntegerField(null=True, blank=True, help_text="Optional for now")
    photo_before = models.ImageField(upload_to="meter/%Y/%m/", null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    qty = models.PositiveIntegerField(null=True, blank=True)
    spoilt = models.PositiveIntegerField(default=0, help_text="Spoilt sheets")
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    meter_after = models.PositiveIntegerField(null=True, blank=True)
    photo_after = models.ImageField(upload_to="meter/%Y/%m/", null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    history = HistoricalRecords()

    @property
    def meter_pages(self):
        if self.meter_after is None or self.meter_before is None:
            return None
        return self.meter_after - self.meter_before


class OtherPrint(Cancellable):
    """Non-exam work on a copier, so every meter page is accounted for."""

    description = models.CharField(max_length=200)
    machine = models.CharField(max_length=60, default="Main copier")
    meter_before = models.PositiveIntegerField()
    meter_after = models.PositiveIntegerField()
    photo_before = models.ImageField(upload_to="meter/%Y/%m/", null=True, blank=True)
    photo_after = models.ImageField(upload_to="meter/%Y/%m/", null=True, blank=True)
    history = HistoricalRecords()


class StoreReceipt(Cancellable):
    """The store keeper's own fold-and-count of a printed exam."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="receipts")
    qty = models.PositiveIntegerField()
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    serial_from = models.PositiveIntegerField(null=True, blank=True)
    serial_to = models.PositiveIntegerField(null=True, blank=True)
    # Counts that don't match the printer: the store counts twice; if it still differs, the count is
    # disputed and nothing can be issued until the owner or a manager decides the right number.
    disputed = models.BooleanField(default=False)
    printed_qty = models.PositiveIntegerField(null=True, blank=True, help_text="What the printer posted, when the counts differed")
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    resolution = models.CharField(max_length=300, blank=True)
    history = HistoricalRecords()


class StoreCountTry(Base):
    """A store count that didn't match the printer's and was not saved: the store keeper counts again."""

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="count_tries")
    qty = models.PositiveIntegerField()


class School(Base):
    name = models.CharField(max_length=200)
    district = models.CharField(max_length=100, blank=True)
    contact = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    candidates = models.PositiveIntegerField(default=0)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True, help_text="Set from the first visit with GPS")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    merged_into = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    history = HistoricalRecords()

    class Meta(Base.Meta):
        ordering = ["name"]

    def __str__(self):
        return self.name


class Issue(Cancellable):
    """Copies handed to a sales person at the store (issued by the store keeper, the owner or a manager)."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="issues")
    sales = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="issues")
    qty = models.PositiveIntegerField()
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    serials = models.CharField(max_length=500, blank=True)
    # Blind count: the sales person counts what they were given without seeing the store's number.
    # Only a count that matches accepts the copies; a different count is held for the manager.
    # A mismatch is counted again together; still different, it is disputed and the owner or a manager decides.
    # The store keeper, the owner or a manager can issue; the sales person counts at the store as they collect.
    sales_count = models.PositiveIntegerField(null=True, blank=True, help_text="What the sales person counted (last try)")
    count_tries = models.PositiveSmallIntegerField(default=0)
    accepted_at = models.DateTimeField(null=True, blank=True)
    disputed = models.BooleanField(default=False)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    resolution = models.CharField(max_length=300, blank=True)
    # When the owner or a manager gives copies, the store keeper taps "Handed over" once the sales person collects
    # them; only then can the sales person count. When the store keeper issues, it is handed over at once.
    handed_at = models.DateTimeField(null=True, blank=True)
    handed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    history = HistoricalRecords()


class Return(Cancellable):
    """Unsold copies a sales person brings back to the store."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="returns")
    sales = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="returns")
    qty = models.PositiveIntegerField()
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    serials = models.CharField(max_length=500, blank=True)
    # Two blind counts: the store keeper's (qty) and the sales person's. A match accepts the return; a mismatch is
    # counted again together; still different, it is disputed and the owner or a manager decides.
    sales_count = models.PositiveIntegerField(null=True, blank=True)
    count_tries = models.PositiveSmallIntegerField(default=0)
    store_try = models.PositiveIntegerField(null=True, blank=True, help_text="The store keeper's last count that didn't match")
    accepted_at = models.DateTimeField(null=True, blank=True)
    disputed = models.BooleanField(default=False)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    resolution = models.CharField(max_length=300, blank=True)
    # A sales person can start a return: they tap "Handed over" with their own count, and the store keeper then counts
    # blind (counted_at empty until they do). When the store keeper records the return, both happen at once.
    handed_at = models.DateTimeField(null=True, blank=True)
    counted_at = models.DateTimeField(null=True, blank=True)
    counted_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    history = HistoricalRecords()


class Method(models.TextChoices):
    CASH = "cash", "Cash"
    MOMO = "momo", "Mobile money"
    UNPAID = "unpaid", "Not paid yet"


class Visit(Cancellable):
    """A sale to a school, recorded by the sales person."""

    class PriceStatus(models.TextChoices):
        OK = "ok", "At set price"
        PENDING = "pending", "Waiting for owner"
        APPROVED = "approved", "Discount approved"
        REJECTED = "rejected", "Discount rejected"

    client_id = models.UUIDField(default=uuid.uuid4, unique=True, help_text="Made on the phone so offline retries never duplicate")
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="visits")
    sales = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="visits")
    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="visits")
    date = models.DateField()
    copies = models.PositiveIntegerField()
    classes = models.JSONField(default=dict, blank=True, help_text="Optional split by class, e.g. {\"P7\": 40, \"P6\": 20}")
    price = models.PositiveIntegerField()
    price_reason = models.CharField(max_length=300, blank=True)
    price_status = models.CharField(max_length=10, choices=PriceStatus.choices, default=PriceStatus.OK)
    price_decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    paid = models.PositiveIntegerField(default=0)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    momo_id = models.CharField(max_length=60, blank=True)
    note_no = models.CharField(max_length=40, help_text="Delivery note number")
    note_photo = models.ImageField(upload_to="notes/%Y/%m/", null=True, blank=True)
    serials = models.CharField(max_length=500, blank=True)
    due = models.DateField(null=True, blank=True, help_text="Date the school promised to pay")
    notes = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    confirmation = models.CharField(max_length=20, blank=True, help_text="School's SMS reply: confirmed / disputed")
    history = HistoricalRecords()

    @property
    def value(self):
        price = self.exam.price if self.price_status == self.PriceStatus.REJECTED else self.price
        return self.copies * price


class Payment(Cancellable):
    """Money a school pays later against a debt."""

    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, related_name="payments")
    amount = models.PositiveIntegerField()
    method = models.CharField(max_length=10, choices=Method.choices[:2], default=Method.CASH)
    momo_id = models.CharField(max_length=60, blank=True)
    sales = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="payments_collected",
                              help_text="Set when a sales person collected the cash")
    history = HistoricalRecords()


class CashHandover(Cancellable):
    """Cash a sales person hands to the store keeper."""

    sales = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="cash_handovers")
    amount = models.PositiveIntegerField()
    history = HistoricalRecords()


class OwnerHandover(Cancellable):
    """Cash the store keeper hands to the owner; the owner confirms it."""

    amount = models.PositiveIntegerField()
    method = models.CharField(max_length=30, default="Cash in hand")
    ref = models.CharField(max_length=80, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    history = HistoricalRecords()


class PaperIssue(Cancellable):
    """Reams of paper the owner gives the printer."""

    reams = models.PositiveIntegerField()
    sheets_per_ream = models.PositiveIntegerField(default=500)
    history = HistoricalRecords()

    @property
    def sheets(self):
        return self.reams * self.sheets_per_ream


class LeftoverCount(Cancellable):
    """The store keeper's final count of copies left in the store when a term exam closes.
    They count blind: the system's figure is frozen in `expected` and never shown to them."""

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="leftover_counts")
    counted = models.PositiveIntegerField()
    expected = models.IntegerField()
    history = HistoricalRecords()

    PARENTS = ("exam",)

    class Meta(Cancellable.Meta):
        ordering = ["-created_at"]


class StockCount(Cancellable):
    """An unannounced count by the owner. Expected figures are frozen at save time."""

    paper_counted = models.PositiveIntegerField(null=True, blank=True)
    paper_expected = models.IntegerField(null=True, blank=True)
    history = HistoricalRecords()


class StockCountItem(models.Model):
    count = models.ForeignKey(StockCount, on_delete=models.CASCADE, related_name="items")
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="+")
    counted = models.PositiveIntegerField()
    expected = models.IntegerField()


class SchoolCheck(Cancellable):
    class Kind(models.TextChoices):
        CALL = "call", "Owner phoned the school"
        SMS = "sms", "School replied to SMS"
        LEAK = "leak", "School has our exams but is not in the records"

    class Result(models.TextChoices):
        MATCH = "match", "Matches records"
        MISMATCH = "mismatch", "Does not match"
        NOREACH = "noreach", "Could not reach"

    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CALL)
    school = models.ForeignKey(School, on_delete=models.PROTECT, null=True, blank=True, related_name="checks")
    school_name = models.CharField(max_length=200, blank=True)
    visit = models.ForeignKey(Visit, on_delete=models.PROTECT, null=True, blank=True, related_name="checks")
    result = models.CharField(max_length=10, choices=Result.choices, blank=True)
    note = models.CharField(max_length=300, blank=True)
    history = HistoricalRecords()


class MomoLine(Base):
    """One payment from the owner's mobile money statement (pasted or webhook)."""

    SHARED_WHEN_NO_BRANCH = True  # webhook payments come to the business number, not one branch

    tx_id = models.CharField(max_length=60, unique=True)
    amount = models.PositiveIntegerField()
    payer = models.CharField(max_length=60, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    source = models.CharField(max_length=20, default="statement")


class CorrectionRequest(Base):
    """A worker reports a mistake; only the owner can cancel the record."""

    target_type = models.CharField(max_length=40)
    target_id = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=300)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution = models.CharField(max_length=20, blank=True)
    history = HistoricalRecords()


# Records the owner may cancel through the API, by short name.
CANCELLABLE = {
    "exam": Exam,
    "print": PrintRun,
    "other": OtherPrint,
    "receipt": StoreReceipt,
    "issue": Issue,
    "return": Return,
    "visit": Visit,
    "payment": Payment,
    "cash": CashHandover,
    "handover": OwnerHandover,
    "paper": PaperIssue,
    "count": StockCount,
    "check": SchoolCheck,
}


class Notification(models.Model):
    """An in-app message to one person. Urgent ones ring loudly on their phone."""

    class Level(models.TextChoices):
        INFO = "info", "Information"
        ACTION = "action", "Needs action"
        URGENT = "urgent", "Urgent warning"

    recipient = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="notifications")
    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    link = models.CharField(max_length=200, blank=True)
    photos = models.JSONField(default=list, blank=True)
    key = models.CharField(max_length=64, blank=True, help_text="Stops the same warning being sent twice")
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "read_at"])]
        constraints = [models.UniqueConstraint(fields=["recipient", "key"], condition=~models.Q(key=""), name="one_notification_per_key")]


class DayClose(Base):
    """A sales person's end-of-day count: copies and cash they say they have, against the system."""

    sales = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="day_closes")
    date = models.DateField()
    copies_declared = models.JSONField(default=dict, help_text="{exam_id: copies in hand}")
    copies_expected = models.JSONField(default=dict)
    cash_declared = models.IntegerField(default=0)
    cash_expected = models.IntegerField(default=0)
    note = models.CharField(max_length=300, blank=True)
    confirmed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    store_result = models.CharField(max_length=10, blank=True, help_text="match / mismatch")
    store_note = models.CharField(max_length=300, blank=True)
    history = HistoricalRecords()

    class Meta(Base.Meta):
        constraints = [models.UniqueConstraint(fields=["sales", "date"], name="one_close_per_day")]

    @property
    def copy_gaps(self):
        keys = set(self.copies_declared) | set(self.copies_expected)
        return {k: int(self.copies_declared.get(k, 0)) - int(self.copies_expected.get(k, 0)) for k in keys
                if int(self.copies_declared.get(k, 0)) != int(self.copies_expected.get(k, 0))}

    @property
    def cash_gap(self):
        return self.cash_declared - self.cash_expected


class PushSubscription(models.Model):
    """A phone that agreed to get alerts while the app is closed (Web Push)."""

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=600, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)


class CopyScan(models.Model):
    """Someone scanned the QR code on a copy to check it is genuine."""

    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="scans")
    serial = models.PositiveIntegerField()
    result = models.CharField(max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)


class PushKeys(models.Model):
    """The server's Web Push key pair, made automatically on first use (unless set in the environment)."""

    public_key = models.CharField(max_length=200)
    private_key = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)


class Expense(Cancellable):
    """Money spent running the printery, so profit can be worked out."""

    class Category(models.TextChoices):
        PAPER = "paper", "Paper"
        TONER = "toner", "Toner and ink"
        MACHINE = "machine", "Copier repair and service"
        TRANSPORT = "transport", "Transport"
        WAGES = "wages", "Wages"
        COMMISSION = "commission", "Sales commission"
        RENT = "rent", "Rent and power"
        OTHER = "other", "Other"

    date = models.DateField()
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    amount = models.PositiveIntegerField()
    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, null=True, blank=True, related_name="expenses",
                             help_text="Set when the cost belongs to one exam (its paper, toner, transport)")
    note = models.CharField(max_length=200, blank=True)
    history = HistoricalRecords()


class Feedback(Base):
    """A problem or idea from a worker, especially during the pilot."""

    text = models.TextField()
    page = models.CharField(max_length=100, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)


CANCELLABLE["expense"] = Expense


class DebtNote(Base):
    """A note on a school that owes money, often a promise to pay a set amount by a date."""

    school = models.ForeignKey(School, on_delete=models.PROTECT, related_name="debt_notes")
    text = models.CharField(max_length=500)
    promised_amount = models.PositiveIntegerField(null=True, blank=True)
    promised_date = models.DateField(null=True, blank=True)
    history = HistoricalRecords()

    class Meta(Base.Meta):
        ordering = ["-created_at"]


class WhatsAppMessage(models.Model):
    """A WhatsApp debt reminder sent automatically (WhatsApp Business API)."""

    school = models.ForeignKey(School, on_delete=models.CASCADE, related_name="whatsapp_messages")
    kind = models.CharField(max_length=20)  # before_due, overdue, weekly
    key = models.CharField(max_length=80, blank=True, db_index=True, help_text="Stops the same reminder being sent twice")
    phone = models.CharField(max_length=20)
    amount = models.PositiveIntegerField()
    status = models.CharField(max_length=10)  # sent, failed
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class WeeklyReport(models.Model):
    """A person's report for one week (Monday to Sunday), made and sent automatically every Monday morning.
    The PDF is kept in the database (a few dozen KB each), so it is never a public file and a scheduled job on
    another machine can make it too."""

    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="weekly_reports")
    branch = models.ForeignKey("accounts.Branch", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=10)  # sales, store, printer, manager, admin
    start = models.DateField()
    end = models.DateField()
    title = models.CharField(max_length=200)
    filename = models.CharField(max_length=200)
    pdf = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)
    emailed_to = models.CharField(max_length=254, blank=True)
    email_error = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-start", "user__first_name"]
        constraints = [models.UniqueConstraint(fields=["user", "start"], name="one_weekly_report_per_person")]


class CopyRequest(Base):
    """A sales person or store keeper asks for more copies of an exam (one class of a term exam, or any exam).
    The manager approves it, which places the extra print order, or turns it down with a reason."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for the manager"
        APPROVED = "approved", "Approved: sent to printing"
        DECLINED = "declined", "Turned down"
        WITHDRAWN = "withdrawn", "Withdrawn"

    exam = models.ForeignKey(Exam, on_delete=models.PROTECT, related_name="copy_requests")
    qty = models.PositiveIntegerField()
    schools = models.CharField(max_length=300, blank=True, help_text="Which schools want them")
    note = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    approved_qty = models.PositiveIntegerField(null=True, blank=True)
    decided_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    order = models.ForeignKey(Exam, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                              help_text="The print order made when it was approved")
    history = HistoricalRecords()

    PARENTS = ("exam",)

    class Meta(Base.Meta):
        ordering = ["-created_at"]


class BranchSettings(models.Model):
    """A branch's settings, set on the Settings screen by its manager or the super admin.
    Prices per copy live here, so an order only says how many copies to print."""

    branch = models.OneToOneField("accounts.Branch", on_delete=models.CASCADE, null=True, blank=True, related_name="settings")
    bot_lower = models.PositiveIntegerField(null=True, blank=True, help_text="BOT, Baby class to P.3 (UGX per copy)")
    bot_upper = models.PositiveIntegerField(null=True, blank=True, help_text="BOT, P.4 to P.7")
    mot_lower = models.PositiveIntegerField(null=True, blank=True)
    mot_upper = models.PositiveIntegerField(null=True, blank=True)
    eot_lower = models.PositiveIntegerField(null=True, blank=True)
    eot_upper = models.PositiveIntegerField(null=True, blank=True)
    oth_lower = models.PositiveIntegerField(null=True, blank=True, help_text="Other exams by class (mocks, tests), Baby class to P.3")
    oth_upper = models.PositiveIntegerField(null=True, blank=True, help_text="Other exams by class, P.4 to P.7")
    other_price = models.PositiveIntegerField(null=True, blank=True, help_text="Any exam not for a class (e.g. secondary mocks)")
    copiers = models.JSONField(default=list, blank=True, help_text="Names of the branch's copiers; printers pick one")
    smart = models.JSONField(default=dict, blank=True, help_text="Smart checks limits changed from their defaults")
    meter_required = models.BooleanField(default=False, help_text="Printing needs the copier meter reading and a photo, before and after (set by the super admin)")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    history = HistoricalRecords()


class SmartFlag(models.Model):
    """An unusual entry the owner looked at and marked as fine, so Smart checks stops showing it."""

    key = models.CharField(max_length=80, unique=True)
    dismissed_at = models.DateTimeField(auto_now_add=True)
    dismissed_by = models.ForeignKey(USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+")


class StoredFile(models.Model):
    """A photo kept in the database (see db_storage.py), so it survives deploys."""

    name = models.CharField(max_length=255, unique=True)
    content = models.BinaryField()
    size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=100, default="image/jpeg")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name
