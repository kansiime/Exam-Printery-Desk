"""A system already in use gets a "Main branch" holding everything recorded so far and every worker,
so nothing changes for them until the super admin adds more branches."""
from django.db import migrations

BUSINESS = ["Exam", "PrintRun", "OtherPrint", "StoreReceipt", "School", "Issue", "Return", "Visit", "Payment",
            "CashHandover", "OwnerHandover", "PaperIssue", "StockCount", "SchoolCheck", "MomoLine", "CorrectionRequest",
            "DayClose", "Expense", "Feedback", "DebtNote"]


def forwards(apps, schema_editor):
    Branch = apps.get_model("accounts", "Branch")
    User = apps.get_model("accounts", "User")
    workers = User.objects.filter(branch__isnull=True, is_superuser=False).exclude(role="owner")
    models = [apps.get_model("printery", name) for name in BUSINESS]
    if Branch.objects.exists() or not (workers.exists() or any(m.objects.exists() for m in models)):
        return  # a new, empty system: the super admin creates the first branch
    main = Branch.objects.create(name="Main branch")
    for m in models:
        m.objects.filter(branch__isnull=True).update(branch=main)
        hist = apps.get_model("printery", "Historical" + m.__name__) if m.__name__ not in ("MomoLine", "Feedback") else None
        if hist is not None:
            hist.objects.filter(branch__isnull=True).update(branch=main)
    workers.update(branch=main)
    apps.get_model("accounts", "HistoricalUser").objects.filter(branch__isnull=True, is_superuser=False).exclude(role="owner").update(branch=main)


class Migration(migrations.Migration):
    dependencies = [
        ("printery", "0007_branch_on_every_record"),
        ("accounts", "0006_branches_and_managers"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
