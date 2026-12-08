"""Make and send last week's reports to everyone who hasn't had them. Safe to run as often as you like."""
from django.core.management.base import BaseCommand

from printery.weekly import send_weekly_reports


class Command(BaseCommand):
    help = "Send each person their report for last week (PDF in the app, and by email when email is set up)."

    def handle(self, *args, **opts):
        self.stdout.write(f"Weekly reports: {send_weekly_reports()} made and sent.")
