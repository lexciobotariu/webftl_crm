"""Agents connected before 0.50.0 keep access to everything: their tokens get the new Leads scopes."""
from django.db import migrations

LEADS_SCOPES = ('leads:read', 'leads:write')


def add_leads_scopes(apps, schema_editor):
    AccessToken = apps.get_model('oauth2_provider', 'AccessToken')
    for token in AccessToken.objects.all().only('pk', 'scope'):
        scopes = token.scope.split()
        missing = [scope for scope in LEADS_SCOPES if scope not in scopes]
        if missing:
            AccessToken.objects.filter(pk=token.pk).update(scope=' '.join(scopes + missing))


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0003_labels_blocklist_import'),
        ('oauth2_provider', '0022_refreshtoken_token_family_index'),
    ]

    operations = [
        migrations.RunPython(add_leads_scopes, migrations.RunPython.noop),
    ]
