"""Leads that unsubscribed before 0.55.2 get what an unsubscribe does now: label Unsubscribed and Lost while open."""
from django.db import migrations

REASON = 'Unsubscribed'


def unsubscribed(apps, schema_editor):
    Lead = apps.get_model('leads', 'Lead')
    LeadLabel = apps.get_model('leads', 'LeadLabel')
    LeadStatus = apps.get_model('leads', 'LeadStatus')
    ClientMessage = apps.get_model('clients', 'ClientMessage')
    leads = Lead.objects.filter(do_not_contact=True, do_not_contact_reason=REASON)
    if not leads.exists():
        return
    label = LeadLabel.objects.filter(name__iexact=REASON).first() or LeadLabel.objects.create(
        name=REASON, color='#f97316', position=LeadLabel.objects.count(),
    )
    lost = LeadStatus.objects.filter(kind='lost').order_by('position', 'pk').first()
    for lead in leads.select_related('status'):
        lead.labels.add(label)
        if lost is not None and lead.status.kind == 'open' and lead.client_id is None:
            lead.status = lost
            lead.lost_reason = lead.lost_reason or REASON
            lead.save()
        ClientMessage.objects.filter(lead=lead, state__in=('draft', 'queued')).update(
            state='skipped', error='Skipped: they unsubscribed.',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0008_bounced_leads'),
    ]

    operations = [
        migrations.RunPython(unsubscribed, migrations.RunPython.noop),
    ]
