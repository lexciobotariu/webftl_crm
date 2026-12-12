"""Read replies from the connected mailboxes and send the queued lead emails.

Runs every two minutes from a Dokploy schedule: ``*/2 * * * *`` with
``python manage.py run_mailboxes``. Safe to run twice at once: each queued
email is locked while it is sent.
"""
from django.core.management.base import BaseCommand

from apps.crm import outbox


class Command(BaseCommand):
    help = 'Read replies in CRM threads and send queued emails inside the sending window.'

    def handle(self, *args, **options):
        report = outbox.run()
        for error in report['errors']:
            self.stderr.write(error)
        self.stdout.write(f'{report["received"]} received, {report["sent"]} sent')
