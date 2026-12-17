from django.db import models as djm
from django.db import transaction
from rest_framework import serializers


class RelativeImageField(serializers.ImageField):
    """Photos as /media/... paths, so they load through whichever address the person signed in on."""

    def to_representation(self, value):
        return value.url if value else None


serializers.ModelSerializer.serializer_field_mapping[djm.ImageField] = RelativeImageField

from accounts.models import Branch, User

from .branching import ALL, scope, user_in_scope

from .models import (
    CashHandover, CorrectionRequest, Exam, Expense, Feedback, Issue, Method, MomoLine, OtherPrint, OwnerHandover,
    PaperIssue, Payment, PrintRun, Return, School, SchoolCheck, StoreReceipt, Visit,
)
from .services import Ledger, parse_serials
from .models import LEVELS, Level

CLASS_LABEL = dict(Level.choices)


def clean_classes(value, total, exam, field="classes"):
    """An optional split of a number by class (Baby to P.7). Left out, it is simply not recorded.
    Term exam classes are already one class each, so no split is kept for them.
    Filled in, the classes must add up to the total."""
    if not value or (exam is not None and exam.level):
        return {}
    if not isinstance(value, dict):
        raise serializers.ValidationError({field: "Send the classes as numbers, e.g. {\"P7\": 40}."})
    out = {}
    for code in LEVELS:
        raw = value.get(code)
        if raw in (None, "", 0, "0"):
            continue
        try:
            n = int(raw)
        except (TypeError, ValueError):
            raise serializers.ValidationError({field: f"{CLASS_LABEL[code]}: enter a whole number."})
        if n < 0:
            raise serializers.ValidationError({field: f"{CLASS_LABEL[code]} can't be below 0."})
        if n:
            out[code] = n
    unknown = set(value) - set(LEVELS)
    if unknown:
        raise serializers.ValidationError({field: f"Unknown class: {', '.join(sorted(unknown))}."})
    if out and total is not None and sum(out.values()) != total:
        raise serializers.ValidationError({field: f"The classes add up to {sum(out.values()):,}, but the total is {total:,}."})
    return out


def check_serials(exam, text, qty):
    nums = parse_serials(text)
    if nums is None:
        raise serializers.ValidationError({"serials": "Write serial numbers like 001-040 or 5, 7, 9-12."})
    if exam.numbered and not nums:
        raise serializers.ValidationError({"serials": "This exam is numbered. Enter the serial numbers."})
    if nums and len(nums) != qty:
        raise serializers.ValidationError({"serials": f"You entered {len(nums)} serial numbers for {qty} copies."})


def not_closed(exam):
    if exam.closed_at:
        raise serializers.ValidationError(f"{exam.name} is closed, so its records are locked. The owner can reopen it.")


def momo_id_used(tx):
    # A mobile money transaction ID can only be used once in the whole business, whichever branch.
    tx = tx.strip().upper()
    return Visit.unscoped.filter(momo_id__iexact=tx, cancelled_at__isnull=True).exists() or \
        Payment.unscoped.filter(momo_id__iexact=tx, cancelled_at__isnull=True).exists()


def same_branch(user, label="That person"):
    if not user_in_scope(user):
        raise serializers.ValidationError(f"{label} works in another branch.")


class UserSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="display_name", read_only=True)
    password = serializers.CharField(write_only=True, required=False, min_length=8)
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), allow_null=True, required=False)
    branch_name = serializers.CharField(source="branch.name", read_only=True, default="")
    last_sign_in = serializers.DateTimeField(source="last_login", read_only=True)
    last_active = serializers.DateTimeField(read_only=True, default=None)  # latest activity on a signed-in device
    devices = serializers.IntegerField(read_only=True, default=0)  # devices signed in now

    class Meta:
        model = User
        fields = ["id", "username", "first_name", "last_name", "name", "role", "phone", "email", "is_active", "password", "commission_percent",
                  "locked_until", "branch", "branch_name", "last_sign_in", "last_active", "devices"]
        read_only_fields = ["locked_until"]

    def validate(self, data):
        """Who may make whom: the super admin makes anyone, in any branch; a branch manager makes
        printers, store keepers and sales people in their own branch only."""
        actor, u = self.context["request"].user, self.instance
        role = data.get("role", u.role if u else User.Role.SALES)
        bosses = (User.Role.OWNER, User.Role.MANAGER)
        if u is not None and u.pk == actor.pk:
            if "role" in data and data["role"] != u.role:
                raise serializers.ValidationError({"role": "You can't change your own job."})
            if data.get("is_active") is False:
                raise serializers.ValidationError({"is_active": "You can't switch off your own account."})
            if "branch" in data and data["branch"] != u.branch:
                raise serializers.ValidationError({"branch": "You can't move yourself to another branch."})
        if not actor.is_admin:
            if role in bosses or (u is not None and u.pk != actor.pk and (u.role in bosses or u.is_superuser)):
                raise serializers.ValidationError({"role": "Only the super admin can create or change managers and super admins."})
            data["branch"] = actor.branch  # a manager's team is always in their own branch
            return data
        if role == User.Role.OWNER:
            data["branch"] = None  # the super admin is over every branch
            return data
        if "branch" not in data and u is None:
            s = scope()
            data["branch"] = Branch.objects.filter(pk=s).first() if s not in (ALL, None) else None
        branch = data.get("branch", u.branch if u else None)
        if branch is None and Branch.objects.exists():
            raise serializers.ValidationError({"branch": "Choose the branch this person works in."})
        if branch is not None and not branch.is_active and (u is None or data.get("branch") != u.branch):
            raise serializers.ValidationError({"branch": f"{branch.name} is closed. Reopen it first."})
        return data

    def create(self, data):
        password = data.pop("password", None)
        if not password:
            raise serializers.ValidationError({"password": "Set a starting password (8+ characters)."})
        user = User(**data)
        user.set_password(password)
        user.save()
        return user

    def update(self, user, data):
        password = data.pop("password", None)
        for k, v in data.items():
            setattr(user, k, v)
        if password:
            user.set_password(password)
        user.save()
        return user


class ExamSerializer(serializers.ModelSerializer):
    def to_representation(self, exam):
        data = super().to_representation(exam)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is not None and not user.is_superuser and user.role in (User.Role.STORE, User.Role.SALES):
            data.pop("ordered_qty", None)  # counts are blind: no number to copy from
            data.pop("classes", None)
        return data

    class Meta:
        model = Exam
        fields = ["id", "name", "ordered_qty", "price", "pages", "sides", "numbered", "note", "exam_date", "created_at", "closed_at",
                  "series", "level", "order_no", "classes"]
        # Term exam classes are made through /api/series/, so their price follows the round's price bands.
        read_only_fields = ["closed_at", "series", "level", "order_no"]
        extra_kwargs = {"price": {"required": False}}  # from Settings ("other exams") when not given

    def validate(self, data):
        if self.instance is None and not data.get("price"):
            from .branch_settings import other_price
            price = other_price()
            if not price:
                raise serializers.ValidationError({"price": "Set the price per copy for other exams in Settings first."})
            data["price"] = price
        if "classes" in data:
            qty = data.get("ordered_qty", getattr(self.instance, "ordered_qty", None))
            data["classes"] = clean_classes(data["classes"], qty, self.instance)
        return data


def check_copier(data):
    """The copier must be one of the branch's (from Settings) and not be running another job:
    a copier runs one job at a time, or the meter readings of two jobs overlap."""
    from . import branch_settings as BS
    exam = data.get("exam")
    branch_id = getattr(exam, "branch_id", None)
    listed = BS.copiers(branch_id)
    if not data.get("machine"):
        # Copiers are no longer chosen on the screen: the job is put on the branch's (first) copier,
        # and jobs may overlap, so there is no "busy" check.
        data["machine"] = listed[0]
        return data
    name = BS.copier_name(data.get("machine"), branch_id) if data.get("machine") else (listed[0] if len(listed) == 1 else None)
    if not name:
        raise serializers.ValidationError({"machine": "Pick a copier from the list. The manager adds copiers in Settings."})
    data["machine"] = name
    run = PrintRun.objects.filter(machine__iexact=name, done_at__isnull=True).select_related("exam", "created_by").first()
    if run:
        who = run.created_by.display_name if run.created_by else "Someone"
        raise serializers.ValidationError({"machine": f"{name} is busy: {who} is printing {run.exam.name}. "
                                                      f"Use another copier, or wait until they post the count."})
    return data


def meter_needed(exam):
    """The super admin decides in Settings, per branch, whether the meter reading and photo are needed."""
    from . import branch_settings as BS
    return BS.meter_required(getattr(exam, "branch_id", None))


class PrintStartSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintRun
        fields = ["id", "exam", "machine", "meter_before", "photo_before", "started_at"]
        read_only_fields = ["started_at"]

    def validate(self, data):
        not_closed(data["exam"])
        if PrintRun.objects.filter(exam=data["exam"]).exists():
            raise serializers.ValidationError("This exam has already been started. Cancel the old run first.")
        if meter_needed(data["exam"]):
            if data.get("meter_before") is None:
                raise serializers.ValidationError({"meter_before": "Enter the meter reading before printing."})
            if not data.get("photo_before"):
                raise serializers.ValidationError({"photo_before": "Take a photo of the meter before printing."})
        return check_copier(data)


class PrintFinishSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrintRun
        fields = ["qty", "spoilt", "meter_after", "photo_after", "classes"]
        extra_kwargs = {"qty": {"required": True}, "meter_after": {"required": False}}

    def validate(self, data):
        if self.instance.done_at:
            raise serializers.ValidationError("This printing is already posted.")
        not_closed(self.instance.exam)
        if meter_needed(self.instance.exam):
            if data.get("meter_after") is None:
                raise serializers.ValidationError({"meter_after": "Enter the meter reading after printing."})
            if not data.get("photo_after"):
                raise serializers.ValidationError({"photo_after": "Take a photo of the meter after printing."})
        if data.get("meter_after") is not None and self.instance.meter_before is not None and data["meter_after"] < self.instance.meter_before:
            raise serializers.ValidationError({"meter_after": f"The reading after can't be lower than before ({self.instance.meter_before:,})."})
        data["classes"] = clean_classes(data.get("classes"), data["qty"], self.instance.exam)
        return data


class PrintRunSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True)
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = PrintRun
        fields = ["id", "exam", "exam_name", "machine", "meter_before", "meter_after", "qty", "spoilt",
                  "photo_before", "photo_after", "started_at", "done_at", "by", "created_by", "classes"]


class OtherPrintSerializer(serializers.ModelSerializer):
    class Meta:
        model = OtherPrint
        fields = ["id", "description", "machine", "meter_before", "meter_after", "photo_before", "photo_after", "created_at"]

    def validate(self, data):
        if data["meter_after"] < data["meter_before"]:
            raise serializers.ValidationError({"meter_after": "The reading after can't be lower than before."})
        return check_copier(data)


class ReceiptSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True)

    class Meta:
        model = StoreReceipt
        fields = ["id", "exam", "exam_name", "qty", "serial_from", "serial_to", "created_at", "classes",
                  "disputed", "printed_qty", "resolved_at", "resolution", "counted_by"]
        read_only_fields = ["disputed", "printed_qty", "resolved_at", "resolution"]

    counted_by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    def to_representation(self, r):
        data = super().to_representation(r)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is not None and not user.is_superuser and user.role == User.Role.STORE:
            data.pop("printed_qty", None)  # blind count: the store never sees the printer's figure
        return data

    def validate(self, data):
        exam = data["exam"]
        not_closed(exam)
        if not PrintRun.objects.filter(exam=exam, done_at__isnull=False).exists():
            raise serializers.ValidationError("The printer has not posted this exam yet.")
        if StoreReceipt.objects.filter(exam=exam).exists():
            raise serializers.ValidationError("This exam is already counted.")
        data["classes"] = clean_classes(data.get("classes"), data["qty"], exam)
        if exam.numbered:
            lo, hi = data.get("serial_from"), data.get("serial_to")
            if lo is None or hi is None:
                raise serializers.ValidationError("Enter the lowest and highest serial numbers.")
            if hi < lo:
                raise serializers.ValidationError("The highest serial must be above the lowest.")
            if hi - lo + 1 != data["qty"]:
                raise serializers.ValidationError(f"Serials {lo}–{hi} make {hi - lo + 1} copies, but you counted {data['qty']}. Recount.")
        return data


class SchoolSerializer(serializers.ModelSerializer):
    class Meta:
        model = School
        fields = ["id", "name", "district", "contact", "phone", "candidates"]
        extra_kwargs = {"candidates": {"required": False}}

    def to_internal_value(self, data):
        # Number of candidates is optional: left empty, it is saved as 0 ("not set").
        if hasattr(data, "get") and data.get("candidates") in ("", None) and "candidates" in data:
            data = {**{k: data.get(k) for k in data}, "candidates": 0}
        return super().to_internal_value(data)

    def validate_name(self, name):
        name = name.strip()
        dupes = School.objects.filter(name__iexact=name, merged_into__isnull=True)
        if self.instance:
            dupes = dupes.exclude(pk=self.instance.pk)
        if dupes.exists():
            raise serializers.ValidationError("A school with this name is already on the list. Choose it instead.")
        return name


class IssueSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True)
    sales_name = serializers.CharField(source="sales.display_name", read_only=True)
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    by_role = serializers.CharField(source="created_by.role", read_only=True, default="")
    handed_by_name = serializers.CharField(source="handed_by.display_name", read_only=True, default="")

    class Meta:
        model = Issue
        fields = ["id", "exam", "exam_name", "sales", "sales_name", "qty", "serials", "accepted_at", "created_at", "by", "by_role",
                  "sales_count", "count_tries", "disputed", "classes", "resolution", "handed_at", "handed_by_name"]
        read_only_fields = ["accepted_at", "sales_count", "count_tries", "disputed", "resolution", "handed_at"]

    def to_representation(self, issue):
        data = super().to_representation(issue)
        request = self.context.get("request")
        if request is not None and request.user.role == User.Role.SALES and not request.user.is_superuser and not issue.accepted_at:
            # Blind count: until their own count matches, the sales person doesn't see how many were issued.
            data["qty"] = data["serials"] = None
            data["classes"] = {}
        return data

    def validate(self, data):
        not_closed(data["exam"])
        if data["sales"].role != User.Role.SALES:
            raise serializers.ValidationError("Copies can only be issued to a sales person.")
        same_branch(data["sales"], data["sales"].display_name)
        if StoreReceipt.objects.filter(exam=data["exam"], disputed=True).exists():
            raise serializers.ValidationError("The store count of this exam doesn't match the printer's. "
                                              "The owner or manager must decide the right number before copies are issued.")
        stats = Ledger().exam_stats(data["exam"])
        if data["qty"] > stats["in_store"]:
            raise serializers.ValidationError(f"Only {stats['in_store']:,} copies are in the store.")
        data["classes"] = clean_classes(data.get("classes"), data["qty"], data["exam"])
        check_serials(data["exam"], data.get("serials", ""), data["qty"])
        return data


class ReturnSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True)
    sales_name = serializers.CharField(source="sales.display_name", read_only=True)

    class Meta:
        model = Return
        fields = ["id", "exam", "exam_name", "sales", "sales_name", "qty", "serials", "created_at", "classes",
                  "sales_count", "count_tries", "store_try", "accepted_at", "disputed", "resolution", "by", "handed_at", "counted_at"]
        read_only_fields = ["sales_count", "count_tries", "store_try", "accepted_at", "disputed", "resolution", "handed_at", "counted_at"]

    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    def to_representation(self, r):
        data = super().to_representation(r)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        role = None if user is None or user.is_superuser else user.role
        if role == User.Role.STORE:
            data.pop("sales_count", None)  # blind: neither side sees the other's count until they agree
            if not r.counted_at and not r.accepted_at:
                for k in ("qty", "classes", "serials"):  # handed back by the sales person: the store counts blind
                    data.pop(k, None)
        if role == User.Role.SALES:
            data.pop("store_try", None)  # the store keeper's own number stays theirs
        if role == User.Role.SALES and not r.accepted_at and r.counted_at:
            for k in ("qty", "classes", "serials"):
                data.pop(k, None)
        return data

    def validate(self, data):
        not_closed(data["exam"])
        same_branch(data["sales"], data["sales"].display_name)
        holding = Ledger().sales_stats(data["sales"].id)["per_exam"].get(data["exam"].id, 0)
        if data["qty"] > holding:
            raise serializers.ValidationError(f"{data['sales'].display_name} holds only {holding:,} copies of this exam.")
        data["classes"] = clean_classes(data.get("classes"), data["qty"], data["exam"])
        check_serials(data["exam"], data.get("serials", ""), data["qty"])
        return data


class VisitSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True)
    school_name = serializers.CharField(source="school.name", read_only=True)
    sales_name = serializers.CharField(source="sales.display_name", read_only=True)
    new_school = SchoolSerializer(write_only=True, required=False)
    debt = serializers.SerializerMethodField()

    class Meta:
        model = Visit
        fields = ["id", "client_id", "exam", "exam_name", "school", "school_name", "new_school", "sales", "sales_name",
                  "date", "copies", "price", "price_reason", "price_status", "paid", "method", "momo_id", "note_no",
                  "note_photo", "serials", "due", "notes", "latitude", "longitude", "confirmation", "debt", "created_at", "classes"]
        # The price always comes from the owner's set price for the exam; sales people can't change it.
        read_only_fields = ["sales", "price", "price_reason", "price_status", "confirmation"]
        # client_id uniqueness is handled in the view, so a repeated send returns the saved visit.
        # No delivery note book? Leave the number empty and the app numbers it (DN-000123).
        extra_kwargs = {"school": {"required": False}, "client_id": {"validators": []},
                        "note_no": {"required": False, "allow_blank": True}}

    def get_debt(self, v):
        paid_later = sum(p.amount for p in v.payments.all())
        price = v.exam.price if v.price_status == Visit.PriceStatus.REJECTED else v.price
        return v.copies * price - v.paid - paid_later

    def validate(self, data):
        user = self.context["request"].user
        exam = data["exam"]
        not_closed(exam)
        if not data.get("school") and not data.get("new_school"):
            raise serializers.ValidationError({"school": "Choose the school, or add a new one."})
        holding = Ledger().sales_stats(user.id)["per_exam"].get(exam.id, 0)
        if data["copies"] > holding:
            raise serializers.ValidationError({"copies": f"You hold only {holding:,} copies of this exam."})
        data["classes"] = clean_classes(data.get("classes"), data["copies"], exam)
        check_serials(exam, data.get("serials", ""), data["copies"])
        method, paid = data.get("method", Method.CASH), data.get("paid", 0)
        if method == Method.UNPAID and paid > 0:
            raise serializers.ValidationError({"method": "Choose how the school paid."})
        # Later classes of one delivery share the first class's delivery note, photo and mobile money ID.
        more = self.context.get("same_delivery")
        if method == Method.MOMO and paid > 0:
            if not data.get("momo_id", "").strip():
                raise serializers.ValidationError({"momo_id": "Enter the mobile money transaction ID from the payment SMS."})
            if not more and momo_id_used(data["momo_id"]):
                raise serializers.ValidationError({"momo_id": "That mobile money transaction ID is already recorded."})
        note = data.get("note_no", "").strip()
        if not more and note and Visit.objects.filter(note_no__iexact=note).exists():
            raise serializers.ValidationError({"note_no": "That delivery note number is already used."})
        # The photo of the signed note (or signed invoice) can be added later, from the visit.
        return data

    @transaction.atomic
    def create(self, data):
        new_school = data.pop("new_school", None)
        if new_school:
            existing = School.objects.filter(name__iexact=new_school["name"], merged_into__isnull=True).first()
            data["school"] = existing or School.objects.create(created_by=self.context["request"].user, **new_school)
        data["momo_id"] = data.get("momo_id", "").strip().upper() if data.get("method") == Method.MOMO else ""
        data["note_no"] = data.get("note_no", "").strip()
        data["price"] = data["exam"].price
        data["price_status"] = Visit.PriceStatus.OK
        school = data["school"]
        if data.get("latitude") is not None and school.latitude is None:
            # The first visit with GPS fixes where the school is; later visits are checked against it.
            school.latitude, school.longitude = data["latitude"], data["longitude"]
            school.save(update_fields=["latitude", "longitude"])
        visit = super().create(data)
        if not visit.note_no:
            visit.note_no = f"DN-{visit.id:06d}"
            visit.save(update_fields=["note_no"])
        return visit


class PaymentSerializer(serializers.ModelSerializer):
    school_name = serializers.CharField(source="visit.school.name", read_only=True)
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = Payment
        fields = ["id", "visit", "school_name", "amount", "method", "momo_id", "created_at", "by"]

    def validate(self, data):
        if data.get("method") == Method.MOMO:
            if not data.get("momo_id", "").strip():
                raise serializers.ValidationError({"momo_id": "Enter the mobile money transaction ID."})
            if momo_id_used(data["momo_id"]):
                raise serializers.ValidationError({"momo_id": "That mobile money transaction ID is already recorded."})
            data["momo_id"] = data["momo_id"].strip().upper()
        return data


class CashSerializer(serializers.ModelSerializer):
    sales_name = serializers.CharField(source="sales.display_name", read_only=True)
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = CashHandover
        fields = ["id", "sales", "sales_name", "amount", "created_at", "by"]

    def validate(self, data):
        same_branch(data["sales"], data["sales"].display_name)
        return data


class OwnerHandoverSerializer(serializers.ModelSerializer):
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = OwnerHandover
        fields = ["id", "amount", "method", "ref", "confirmed_at", "created_at", "by"]
        read_only_fields = ["confirmed_at"]


class PaperSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperIssue
        fields = ["id", "reams", "sheets_per_ream", "sheets", "created_at"]


class SchoolCheckSerializer(serializers.ModelSerializer):
    name = serializers.SerializerMethodField()

    class Meta:
        model = SchoolCheck
        fields = ["id", "kind", "school", "school_name", "name", "result", "note", "created_at"]

    def get_name(self, c):
        return c.school.name if c.school else c.school_name


class MomoLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = MomoLine
        fields = ["id", "tx_id", "amount", "payer", "received_at", "source", "created_at"]


class CorrectionSerializer(serializers.ModelSerializer):
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = CorrectionRequest
        fields = ["id", "target_type", "target_id", "reason", "resolved_at", "resolution", "created_at", "by"]
        read_only_fields = ["resolved_at", "resolution"]


class ExpenseSerializer(serializers.ModelSerializer):
    exam_name = serializers.CharField(source="exam.name", read_only=True, default="")
    category_label = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = Expense
        fields = ["id", "date", "category", "category_label", "amount", "exam", "exam_name", "note", "created_at"]


class FeedbackSerializer(serializers.ModelSerializer):
    by = serializers.CharField(source="created_by.display_name", read_only=True, default="")

    class Meta:
        model = Feedback
        fields = ["id", "text", "page", "created_at", "resolved_at", "by"]
        read_only_fields = ["resolved_at"]
