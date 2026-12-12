"""Leads that come from other apps (the API and MCP): one lead per company, never a duplicate.

An app sends what it knows about a company. A company we already have is
recognised by its website domain or its email; then nothing is duplicated:
empty fields are filled in, labels are added, and a changed "about" text
arrives as a note, so what the team wrote stays as it is. Companies that are
clients already, or that asked not to be contacted, are skipped.
"""
from urllib.parse import urlsplit

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.clients.models import Client, ClientContact

from .models import BlockedContact, Lead, LeadLabel, LeadNote, LeadSource, LeadStatus

# Mail providers anyone can sign up to: their domain says nothing about the company.
FREE_MAIL_DOMAINS = frozenset({
    'aol.com', 'btinternet.com', 'gmail.com', 'gmx.com', 'gmx.net', 'googlemail.com', 'hotmail.co.uk',
    'hotmail.com', 'icloud.com', 'live.co.uk', 'live.com', 'mail.com', 'me.com', 'msn.com', 'ntlworld.com',
    'outlook.com', 'proton.me', 'protonmail.com', 'sky.com', 'talktalk.net', 'virginmedia.com',
    'yahoo.co.uk', 'yahoo.com', 'yandex.com', 'zoho.com',
})

# Imported text fields and their longest length (the model's).
TEXT_FIELDS = {
    'name': 255, 'contact_name': 255, 'email': 254, 'phone': 50, 'website': 255, 'address': 2000,
}
# Filled in on an existing lead only while they are empty there.
FILL_IN = ('contact_name', 'email', 'phone', 'website', 'address')

SKIPPED_BLOCKED = 'blocked'
SKIPPED_DO_NOT_CONTACT = 'do_not_contact'
SKIPPED_CLIENT = 'existing_client'


def website_domain(website):
    """``https://www.Roof.co.uk/contact`` -> ``roof.co.uk``; '' when there is none."""
    text = (website or '').strip().lower()
    if not text:
        return ''
    if '://' not in text:
        text = 'http://' + text
    host = (urlsplit(text).hostname or '').strip('.')
    return host[4:] if host.startswith('www.') else host


def email_domain(email):
    return email.rsplit('@', 1)[-1].strip().lower() if '@' in (email or '') else ''


def company_domain(website='', email=''):
    """The company's own domain: the website's, else the email's unless it is a free mail provider."""
    domain = website_domain(website)
    if domain:
        return domain
    domain = email_domain(email)
    return '' if domain in FREE_MAIL_DOMAINS else domain


def blocked_entry(email='', domain=''):
    """The BlockedContact that covers this email or domain, or None."""
    values = {value for value in (email.strip().lower(), email_domain(email), domain) if value}
    if not values:
        return None
    return BlockedContact.objects.filter(value__in=values).first()


def block(value, *, reason='', user=None):
    """Add an email address or a domain to the do-not-contact list (no error when it is there)."""
    value = value.strip().lower()
    if not value:
        return None
    entry, _created = BlockedContact.objects.get_or_create(
        value=value, defaults={'reason': reason[:255], 'created_by': user},
    )
    return entry


def mark_do_not_contact(lead, *, reason='', user=None):
    """Flag the lead and put its email on the list, so a later import is skipped too."""
    lead.do_not_contact = True
    lead.do_not_contact_reason = reason.strip()[:255]
    lead.do_not_contact_at = timezone.now()
    lead.save(update_fields=['do_not_contact', 'do_not_contact_reason', 'do_not_contact_at', 'updated_at'])
    if lead.email:
        block(lead.email, reason=reason or f'Lead {lead.name} marked do not contact', user=user)
    return lead


def find_lead(domain='', email=''):
    """An existing lead with this company domain or this email address."""
    email = email.strip().lower()
    query = Q()
    if domain:
        query |= Q(website__icontains=domain)
        if domain not in FREE_MAIL_DOMAINS:
            query |= Q(email__iendswith='@' + domain)
    if email:
        query |= Q(email__iexact=email)
    if not query:
        return None
    for lead in Lead.objects.filter(query).order_by('pk'):
        if (domain and company_domain(lead.website, lead.email) == domain) or (email and lead.email.lower() == email):
            return lead
    return None


def find_client(domain='', email=''):
    """A client whose email, billing email or a contact's email is this address or on this domain."""
    email = email.strip().lower()
    client_query, contact_query = Q(), Q()
    if domain and domain not in FREE_MAIL_DOMAINS:
        suffix = '@' + domain
        client_query |= Q(email__iendswith=suffix) | Q(billing_email__iendswith=suffix)
        contact_query |= Q(email__iendswith=suffix)
    if email:
        client_query |= Q(email__iexact=email) | Q(billing_email__iexact=email)
        contact_query |= Q(email__iexact=email)
    if not client_query:
        return None
    client = Client.objects.filter(client_query).first()
    if client is None:
        contact = ClientContact.objects.filter(contact_query).select_related('client').first()
        client = contact.client if contact else None
    return client


def _clean(data):
    """Check and trim what the app sent. Raises ValidationError with a message for the app."""
    cleaned = {}
    for field, limit in TEXT_FIELDS.items():
        value = data.get(field)
        if value is None:
            value = ''
        if not isinstance(value, str):
            raise ValidationError(f'{field} must be text.')
        value = value.strip()
        if len(value) > limit:
            raise ValidationError(f'{field} is longer than {limit} characters.')
        cleaned[field] = value
    if not cleaned['name']:
        raise ValidationError('name is required: the company, or the person when there is no company.')
    if cleaned['email']:
        try:
            validate_email(cleaned['email'])
        except ValidationError:
            raise ValidationError(f'{cleaned["email"]} is not an email address.') from None
    about = data.get('about') or ''
    source = data.get('source') or ''
    labels = data.get('labels') or []
    if not isinstance(about, str) or not isinstance(source, str):
        raise ValidationError('about and source must be text.')
    if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
        raise ValidationError('labels must be a list of names.')
    cleaned['about'] = about.strip()
    cleaned['source'] = source.strip()[:50]
    cleaned['labels'] = [label.strip()[:50] for label in labels if label.strip()]
    draft = data.get('draft')
    if draft is not None:
        if not isinstance(draft, dict) or set(draft) - {'subject', 'body'}:
            raise ValidationError('draft must be {"subject": ..., "body": ...}.')
        subject, body = draft.get('subject') or '', draft.get('body') or ''
        if not isinstance(subject, str) or not isinstance(body, str) or not subject.strip() or not body.strip():
            raise ValidationError('draft needs a subject and a body (text).')
        if len(subject) > 255:
            raise ValidationError('draft subject is longer than 255 characters.')
        draft = {'subject': subject, 'body': body}
    cleaned['draft'] = draft
    cleaned['template'], cleaned['variables'] = _template(data)
    if draft is not None and cleaned['template'] is not None:
        raise ValidationError('Send either draft or template, not both.')
    return cleaned


def _template(data):
    """The email template the app names, and the values for its variables."""
    from apps.crm import templating
    from apps.crm.models import EmailTemplate

    key, raw = data.get('template'), data.get('variables')
    try:
        variables = templating.clean_variables(raw)
    except ValueError as error:
        raise ValidationError(str(error)) from None
    if key in (None, ''):
        if variables:
            raise ValidationError('variables need a template.')
        return None, {}
    if not isinstance(key, str):
        raise ValidationError('template must be the key of an email template, like "inactive".')
    template = EmailTemplate.objects.filter(key=key.strip(), is_active=True).first()
    if template is None:
        keys = ', '.join(EmailTemplate.objects.filter(is_active=True).values_list('key', flat=True)) or 'none yet'
        raise ValidationError(f'No active email template {key!r}. Active templates: {keys}.')
    return template, variables


def _labels(names):
    """Labels by name, case-insensitive; an unknown name becomes a new label at the end of the list."""
    labels = []
    for name in names:
        label = LeadLabel.objects.filter(name__iexact=name).first()
        if label is None:
            label = LeadLabel.objects.create(name=name, position=LeadLabel.objects.count())
        labels.append(label)
    return labels


def _source(name):
    if not name:
        return None
    source = LeadSource.objects.filter(name__iexact=name).first()
    return source or LeadSource.objects.create(name=name, position=LeadSource.objects.count())


def _result(lead, *, created, skipped=None, draft=(None, None)):
    message, missing = draft
    result = {
        'lead_id': lead.pk if lead else None,
        'created': created,
        'status': lead.status.name if lead else None,
        'skipped': skipped,
        'draft_id': message.pk if message else None,
    }
    if missing:
        result['missing_variables'] = missing
    return result


def _add_draft(lead, cleaned, user):
    """The app's email for the lead, as a draft to review, only if nothing was written to them yet."""
    from apps.clients.models import ClientMessage
    from apps.crm import outbox, templating
    from apps.tasks.sources import current_name

    nothing = (None, None)
    if not (cleaned['draft'] or cleaned['template']) or not lead.email or lead.is_converted or lead.do_not_contact:
        return nothing
    if lead.messages.filter(state__in=outbox.OUTREACH_STATES).exists() or lead.messages.filter(
        state=ClientMessage.SKIPPED,
    ).exists():
        return nothing
    via = current_name() or 'an app'
    if cleaned['template'] is not None:
        try:
            return outbox.create_draft_from_template(
                lead, cleaned['template'], variables=cleaned['variables'], user=user, via=via,
            ), None
        except templating.MissingVariables as error:
            # No email with a gap in it: the lead says what was missing instead.
            LeadNote.objects.create(
                lead=lead, author=user,
                body=f'No draft from the email template "{cleaned["template"].name}". Missing: {", ".join(error.names)}.',
            )
            return None, error.names
    return outbox.create_draft(
        lead, subject=cleaned['draft']['subject'], body=cleaned['draft']['body'], user=user, via=via,
    ), None


def import_lead(user, data):
    """Create the lead ``data`` describes, or bring the matching one up to date.

    Returns ``{'lead_id', 'created', 'status', 'skipped', 'draft_id'}``, plus
    ``missing_variables`` when the template could not be filled in.
    ``data['draft']`` (``{subject, body}``), or ``data['template']`` (a key)
    with ``data['variables']``, becomes a draft to review when nothing was
    written to the lead yet. ``skipped`` is
    ``'blocked'`` (the address or domain is on the do-not-contact list),
    ``'do_not_contact'`` (the lead is flagged) or ``'existing_client'``; then
    nothing changed. Raises ValidationError for bad data, PermissionDenied
    without the Leads module.
    """
    if not user.has_app_permission('access_leads'):
        raise PermissionDenied('Your permission preset has no access to Leads.')
    cleaned = _clean(data)
    domain = company_domain(cleaned['website'], cleaned['email'])
    with transaction.atomic():
        if blocked_entry(cleaned['email'], domain):
            return _result(None, created=False, skipped=SKIPPED_BLOCKED)
        lead = find_lead(domain, cleaned['email'])
        if lead is not None:
            lead = Lead.objects.select_for_update().get(pk=lead.pk)
            if lead.is_converted:
                return _result(lead, created=False, skipped=SKIPPED_CLIENT)
            if lead.do_not_contact:
                return _result(lead, created=False, skipped=SKIPPED_DO_NOT_CONTACT)
            _update(lead, cleaned, user)
            return _result(lead, created=False, draft=_add_draft(lead, cleaned, user))
        if find_client(domain, cleaned['email']) is not None:
            return _result(None, created=False, skipped=SKIPPED_CLIENT)
        status = LeadStatus.for_imports()
        if status is None:
            raise ValidationError('Add an Open status in Settings > Lead statuses first.')
        lead = Lead.objects.create(
            name=cleaned['name'],
            contact_name=cleaned['contact_name'],
            email=cleaned['email'],
            phone=cleaned['phone'],
            website=cleaned['website'],
            address=cleaned['address'],
            description=cleaned['about'],
            status=status,
            source=_source(cleaned['source']),
            assignee=user,
            created_by=user,
        )
        lead.labels.add(*_labels(cleaned['labels']))
        return _result(lead, created=True, draft=_add_draft(lead, cleaned, user))


def _update(lead, cleaned, user):
    """Fill what the lead lacks, add labels, and keep a changed "about" as a note. Never moves the lead."""
    changed = [field for field in FILL_IN if cleaned[field] and not getattr(lead, field)]
    for field in changed:
        setattr(lead, field, cleaned[field])
    if lead.source_id is None and cleaned['source']:
        lead.source = _source(cleaned['source'])
        changed.append('source')
    lead.save(update_fields=[*changed, 'updated_at'])
    lead.labels.add(*_labels(cleaned['labels']))
    about = cleaned['about']
    if about and about != lead.description.strip() and not lead.lead_notes.filter(body=about).exists():
        LeadNote.objects.create(lead=lead, body=about, author=user)
