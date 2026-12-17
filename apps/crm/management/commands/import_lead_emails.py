"""Bring in older emails with leads, once: everything from or to a lead's email address.

Run by hand after 0.57.0: ``python manage.py import_lead_emails`` (default 90 days,
``--days 30`` for less). New mail is picked up by run_mailboxes from then on.
Safe to run again: messages already stored are skipped.
"""
from django.core.management.base import BaseCommand

from apps.crm import outbox
from apps.crm.models import Mailbox


class Command(BaseCommand):
    help = 'Bring in older emails from and to leads, from every connected mailbox.'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=90)

    def handle(self, *args, days, **options):
        for mailbox in Mailbox.objects.all():
            stored = outbox.backfill(mailbox, days=days)
            self.stdout.write(f'{mailbox.email}: {stored} emails stored')
