from django.core.management.base import BaseCommand

from apps.mcp.oauth import delete_stale_clients


class Command(BaseCommand):
    help = 'Delete self-registered MCP clients that nobody allowed within a day (also done on each registration).'

    def handle(self, *args, **options):
        self.stdout.write(f'Deleted {delete_stale_clients()} unused MCP client(s).')
