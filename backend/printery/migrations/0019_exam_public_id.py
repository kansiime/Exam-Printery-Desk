import uuid

from django.db import migrations, models


def give_codes(apps, schema_editor):
    """Every existing exam gets its own random code for new QR links (old printed links keep working)."""
    Exam = apps.get_model("printery", "Exam")
    for e in Exam._base_manager.filter(public_id__isnull=True).only("pk"):
        Exam._base_manager.filter(pk=e.pk).update(public_id=uuid.uuid4())


HELP = "Random code in the QR links on copies, so they don't show the exam's number"


class Migration(migrations.Migration):

    dependencies = [
        ("printery", "0018_copiers"),
    ]

    operations = [
        migrations.AddField(
            model_name="exam",
            name="public_id",
            field=models.UUIDField(null=True, editable=False, help_text=HELP),
        ),
        migrations.AddField(
            model_name="historicalexam",
            name="public_id",
            field=models.UUIDField(db_index=True, default=uuid.uuid4, editable=False, help_text=HELP),
        ),
        migrations.RunPython(give_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="exam",
            name="public_id",
            field=models.UUIDField(default=uuid.uuid4, unique=True, editable=False, help_text=HELP),
        ),
    ]
