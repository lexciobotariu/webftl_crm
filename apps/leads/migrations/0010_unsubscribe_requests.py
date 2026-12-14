"""Unsubscribe emails taken for auto replies before 0.55.3 (Apple Mail sends them Auto-Submitted):
their leads get Do not contact, the label Unsubscribed and Lost while open."""
from django.db import migrations
from django.db.models.functions import Lower
from django.utils import timezone

REASON = 'Unsubscribed'


def unsubscribe_requests(apps, schema_editor):
    ClientMessage = apps.get_model('clients', 'ClientMessage')
    Lead = apps.get_model('leads', 'Lead')
    LeadLabel = apps.get_model('leads', 'LeadLabel')
    LeadStatus = apps.get_model('leads', 'LeadStatus')
    BlockedContact = apps.get_model('leads', 'BlockedContact')
    requests = ClientMessage.objects.annotate(lowered=Lower('subject')).filter(
        state='received', lead__isnull=False, lowered__startswith='unsubscribe',
    )
    lead_ids = set(requests.values_list('lead_id', flat=True))
    if not lead_ids:
        return
    requests.filter(is_auto_reply=True).update(is_auto_reply=False)
    label = LeadLabel.objects.filter(name__iexact=REASON).first() or LeadLabel.objects.create(
        name=REASON, color='#f97316', position=LeadLabel.objects.count(),
    )
    lost = LeadStatus.objects.filter(kind='lost').order_by('position', 'pk').first()
    for lead in Lead.objects.filter(pk__in=lead_ids).select_related('status'):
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
            state='skipped', error='Skipped: they unsubscribed.',
        )


class Migration(migrations.Migration):

    dependencies = [
        ('leads', '0009_unsubscribed_leads'),
    ]

    operations = [
        migrations.RunPython(unsubscribe_requests, migrations.RunPython.noop),
    ]
