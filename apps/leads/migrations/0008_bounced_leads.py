"""Leads whose email already bounced before 0.55.1 get what a bounce does now:
label Bounced, Do not contact, and Lost while open (drafts and queued emails skipped)."""
from django.db import migrations
from django.utils import timezone

REASON = 'Email bounced'


def bounced(apps, schema_editor):
    Lead = apps.get_model('leads', 'Lead')
    LeadLabel = apps.get_model('leads', 'LeadLabel')
    LeadStatus = apps.get_model('leads', 'LeadStatus')
    BlockedContact = apps.get_model('leads', 'BlockedContact')
    ClientMessage = apps.get_model('clients', 'ClientMessage')
    leads = Lead.objects.filter(messages__is_bounce=True).distinct()
    if not leads.exists():
        return
    label = LeadLabel.objects.filter(name__iexact='Bounced').first() or LeadLabel.objects.create(
        name='Bounced', color='#ef4444', position=LeadLabel.objects.count(),
    )
    lost = LeadStatus.objects.filter(kind='lost').order_by('position', 'pk').first()
    for lead in leads.select_related('status'):
        lead.labels.add(label)
        if not lead.do_not_contact:
            lead.do_not_contact = True
            lead.do_not_contact_reason = REASON
            lead.do_not_contact_at = timezone.now()
            if lead.email:
                BlockedContact.objects.get_or_create(value=lead.email.strip().lower(), defaults={'reason': REASON})
        if lost is not None and lead.status.kind == 'open' and lead.client_id is None:
            lead.status = lost
            lead.lost_reason = lead.lost_reason or REASON
        lead.save()
        ClientMessage.objects.filter(lead=lead, state__in=('draft', 'queued')).update(
            state='skipped', error='Skipped: an earlier email bounced.',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0007_existing_agents_may_send'),
        ('clients', '0011_clientmessage_email_states'),
    ]

    operations = [
        migrations.RunPython(bounced, migrations.RunPython.noop),
    ]
