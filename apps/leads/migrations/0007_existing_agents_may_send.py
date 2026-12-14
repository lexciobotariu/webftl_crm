"""Agents connected before 0.55.0 may send lead emails too: tokens with leads:write get leads:send."""
from django.db import migrations


def add_send_scope(apps, schema_editor):
    AccessToken = apps.get_model('oauth2_provider', 'AccessToken')
    for token in AccessToken.objects.filter(scope__contains='leads:write').only('pk', 'scope'):
        scopes = token.scope.split()
        if 'leads:write' in scopes and 'leads:send' not in scopes:
            AccessToken.objects.filter(pk=token.pk).update(scope=' '.join([*scopes, 'leads:send']))


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0006_hex_colours'),
        ('oauth2_provider', '0022_refreshtoken_token_family_index'),
    ]

    operations = [
        migrations.RunPython(add_send_scope, migrations.RunPython.noop),
    ]
