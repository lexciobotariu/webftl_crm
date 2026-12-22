from django.db import migrations, models


def pin_and_release(apps, schema_editor):
    """Leads that have emails stay on that mailbox; unsent drafts of new leads join the pool."""
    Lead = apps.get_model('leads', 'Lead')
    ClientMessage = apps.get_model('clients', 'ClientMessage')
    for lead in Lead.objects.filter(send_from__isnull=True):
        last = (
            ClientMessage.objects.filter(lead=lead, mailbox__isnull=False, state__in=('sent', 'received'))
            .order_by('-pk').first()
        )
        if last is not None:
            Lead.objects.filter(pk=lead.pk).update(send_from=last.mailbox_id)
        else:
            ClientMessage.objects.filter(lead=lead, state__in=('draft', 'queued')).update(mailbox=None)


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0008_email_footer'),
        ('leads', '0010_unsubscribe_requests'),
        ('clients', '0012_email_templates'),
    ]

    operations = [
        # The default mailbox becomes the first one in the outreach pool.
        migrations.RenameField('mailbox', 'is_default', 'outreach'),
        migrations.AlterModelOptions(
            name='mailbox', options={'ordering': ['-outreach', 'email'], 'verbose_name_plural': 'mailboxes'},
        ),
        migrations.AddField('mailbox', 'daily_limit', models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField('mailbox', 'gap_min', models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField('mailbox', 'gap_max', models.PositiveIntegerField(blank=True, null=True)),
        migrations.AddField('mailbox', 'signature', models.TextField(blank=True)),
        migrations.RunPython(pin_and_release, migrations.RunPython.noop),
    ]
