from django.contrib.auth.models import AbstractUser
from django.db import models
from simple_history.models import HistoricalRecords


class Branch(models.Model):
    """One printery location. Each branch runs its own printing, store, sales, cash and debts;
    its people see only their own branch. The super admin (owner) creates branches and sees them all."""

    name = models.CharField(max_length=120, unique=True)
    location = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True, help_text="A closed branch keeps its records but its people can't sign in")
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey("accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "branches"

    def __str__(self):
        return self.name


class User(AbstractUser):
    """A person who works at the printery. The role decides which screens and
    actions they get. The super admin (owner) creates branches and managers; a
    branch manager runs one branch and creates its workers."""

    class Role(models.TextChoices):
        OWNER = "owner", "Super admin (owner)"
        MANAGER = "manager", "Branch manager"
        PRINTER = "printer", "Printer"
        STORE = "store", "Store keeper"
        SALES = "sales", "Sales person"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.SALES)
    phone = models.CharField(max_length=20, blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True, related_name="people",
                               help_text="Everyone except the super admin works in one branch")
    failed_logins = models.PositiveSmallIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True, help_text="Locked after too many wrong passwords")
    commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0,
                                             help_text="Sales people: commission on money they collect")
    history = HistoricalRecords()

    @property
    def is_admin(self):
        """The super admin: the business owner, over every branch."""
        return self.is_superuser or self.role == self.Role.OWNER

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    def __str__(self):
        return f"{self.display_name} ({self.get_role_display()})"


class PasswordResetCode(models.Model):
    """A one-time code sent by SMS so a worker can set a new password.

    Only a hash of the code is stored. Codes expire and lock after a few wrong tries.
    """

    MAX_ATTEMPTS = 5
    LIFETIME_MINUTES = 15

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reset_codes")
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True, blank=True)


class SignIn(models.Model):
    """Every sign-in attempt, so each person is accountable for what is done under their name."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name="sign_ins")
    username = models.CharField(max_length=150)
    success = models.BooleanField()
    ip = models.GenericIPAddressField(null=True, blank=True)
    device = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]


class ResetRequest(models.Model):
    """A worker asked for a password reset while SMS is not set up; the owner hands them a code."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reset_requests")
    created_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)


class UserSession(models.Model):
    """One signed-in device. Like the AWS console: it ends after a period of no activity (idle limit)
    and after a maximum length even while active, and can be signed out from another device."""

    class End(models.TextChoices):
        SIGNED_OUT = "signed_out", "Signed out"
        IDLE = "idle", "No activity"
        MAX = "max", "Reached the time limit"
        REVOKED = "revoked", "Signed out from another device"
        PASSWORD = "password", "Password changed"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    session_key = models.CharField(max_length=40, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()
    expires_at = models.DateTimeField(help_text="Maximum length: the session ends then even if active")
    ip = models.GenericIPAddressField(null=True, blank=True)
    device = models.CharField(max_length=80, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=12, choices=End.choices, blank=True)
    ended_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-last_seen"]
