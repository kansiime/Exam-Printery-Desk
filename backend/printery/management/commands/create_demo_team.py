"""Create example accounts for trying the system: a super admin (owner), and in a "Main branch"
a branch manager, printer, store keeper and two sales people.

    python manage.py create_demo_team --password choose-a-password

Use only on a test copy. On the real system the owner creates accounts on the Team screen.
"""
from django.core.management.base import BaseCommand

from accounts.models import Branch, User
from printery.branching import adopt_orphans

TEAM = [("owner", "Owner", "owner"), ("manager", "Mary", "manager"), ("printer", "Peter", "printer"), ("store", "Sam", "store"),
        ("musa", "Musa", "sales"), ("sarah", "Sarah", "sales")]


class Command(BaseCommand):
    help = "Create demo accounts (owner, manager, printer, store, musa, sarah) with one password."

    def add_arguments(self, parser):
        parser.add_argument("--password", required=True)

    def handle(self, *args, password, **opts):
        branch = Branch.objects.order_by("id").first()
        if not branch:
            branch = Branch.objects.create(name="Main branch")
            adopt_orphans(branch)
        for username, first, role in TEAM:
            user, created = User.objects.get_or_create(username=username, defaults={"first_name": first, "role": role})
            user.set_password(password)
            user.is_staff = user.is_superuser = role == "owner"
            user.branch = None if role == "owner" else branch
            user.save()
            self.stdout.write(f"{'Created' if created else 'Updated'} {username} ({role})")
