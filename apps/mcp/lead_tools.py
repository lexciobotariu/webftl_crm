"""MCP tools for leads: find, read, add, change, move, note, mark do-not-contact, send the draft.

Same rules as the task tools: the person's own permissions (the Leads
module), no deletes, nothing about money (a lead's estimated value and its
estimates stay out). Emails go to a lead only through send_lead_draft, which
needs its own scope (leads:send) that the person ticks on the consent page.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.clients.models import ClientMessage
from apps.crm import outbox, templating
from apps.crm.models import Company, EmailTemplate
from apps.leads import imports, services
from apps.leads.models import LeadNote, LeadStatus
from apps.tasks.sources import current_name

from .tools import Param, Tool, ToolError

LEADS_READ = 'leads:read'
LEADS_WRITE = 'leads:write'
LEADS_SEND = 'leads:send'
LIST_LIMIT = 100


def _leads(user):
    if not user.has_app_permission('access_leads'):
        raise ToolError('Your permission preset has no access to Leads.')
    return services.visible_leads(user)


def _lead(user, lead_id):
    lead = _leads(user).filter(pk=lead_id).first()
    if lead is None:
        raise ToolError(f'No lead {lead_id}. list_leads shows the ids.')
    return lead


def _status(name):
    status = LeadStatus.objects.filter(name__iexact=(name or '').strip()).first()
    if status is None:
        names = ', '.join(LeadStatus.objects.values_list('name', flat=True))
        raise ToolError(f'No lead status called {name}. The statuses: {names}.')
    return status


def _url(request, lead):
    return request.build_absolute_uri(reverse('lead_detail', args=[lead.pk]))


def lead_summary(request, lead):
    return {
        'id': lead.pk,
        'name': lead.name,
        'contact_name': lead.contact_name or None,
        'email': lead.email or None,
        'website': lead.website or None,
        'status': lead.status.name,
        'status_kind': lead.status.kind,
        'source': lead.source.name if lead.source else None,
        'labels': [label.name for label in lead.labels.all()],
        'assignee': lead.assignee.email if lead.assignee else None,
        'next_follow_up': lead.next_follow_up.isoformat() if lead.next_follow_up else None,
        'do_not_contact': lead.do_not_contact,
        'is_client': lead.is_converted,
        'url': _url(request, lead),
    }


def _draft(lead):
    draft = lead.messages.filter(state=ClientMessage.DRAFT).select_related('template', 'mailbox').first()
    if draft is None:
        return None
    mailbox = draft.mailbox or outbox.lead_mailbox(lead)
    return {
        'id': draft.pk, 'subject': draft.subject, 'body': draft.body, 'to': draft.recipients,
        'from_mailbox': mailbox.email if mailbox else None,
        'template': draft.template.key if draft.template else None, 'variables': draft.variables or {},
    }


def _email_from(message):
    """Who wrote the email: the sender for replies, our mailbox for emails we sent or queued."""
    if message.sender:
        return message.sender
    if message.is_received:
        return None
    return message.mailbox.email if message.mailbox else None


def lead_details(request, lead):
    data = lead_summary(request, lead)
    data.update({
        'phone': lead.phone or None,
        'address': lead.address or None,
        'about': lead.description or None,
        'lost_reason': lead.lost_reason or None,
        'do_not_contact_reason': lead.do_not_contact_reason or None,
        # Our mailbox the conversation is on; null: none yet, any outreach mailbox sends the first email.
        'mailbox': getattr(outbox.lead_mailbox(lead), 'email', None),
        'notes': [
            {
                'author': note.author.name if note.author else None,
                'at': timezone.localtime(note.created_at).isoformat(timespec='minutes'),
                'text': note.body,
            }
            for note in lead.lead_notes.select_related('author')[:10]
        ],
        'draft': _draft(lead),
        'emails': [
            {
                'at': timezone.localtime(message.sent_at or message.created_at).isoformat(timespec='minutes'),
                'direction': 'in' if message.is_received else 'out',
                'state': message.state or 'sent',
                'subject': message.subject,
                'to': message.recipients,
                'from': _email_from(message),
                'mailbox': message.mailbox.email if message.mailbox else None,
                'text': message.body[:2000] or None,
                'failed': message.failed,
                'send_after': message.send_after.isoformat() if message.send_after else None,
            }
            for message in lead.messages.filter(kind='email').exclude(state=ClientMessage.DRAFT)
            .select_related('mailbox')[:10]
        ],
        'created_at': timezone.localtime(lead.created_at).isoformat(timespec='minutes'),
    })
    return data


def list_leads(request, user, text=None, status=None, source=None, label=None, include_closed=False, limit=25,
               queued=False):
    leads = _leads(user)
    if queued:
        leads = leads.filter(messages__state=ClientMessage.QUEUED).distinct()
    if text:
        leads = leads.filter(
            Q(name__icontains=text) | Q(contact_name__icontains=text) | Q(email__icontains=text)
            | Q(website__icontains=text)
        )
    if status:
        leads = leads.filter(status=_status(status))
    elif not include_closed:
        leads = leads.filter(status__kind=LeadStatus.OPEN)
    if source:
        leads = leads.filter(source__name__iexact=source.strip())
    if label:
        leads = leads.filter(labels__name__iexact=label.strip())
    limit = max(1, min(limit or 25, LIST_LIMIT))
    rows = list(leads.order_by('-updated_at', '-pk')[:limit + 1])
    result = [lead_summary(request, lead) for lead in rows[:limit]]
    if queued:
        held = dict(ClientMessage.objects.filter(
            state=ClientMessage.QUEUED, lead__in=[row['id'] for row in result],
        ).values_list('lead_id', 'send_after'))
        for row in result:
            day = held.get(row['id'])
            row['send_after'] = day.isoformat() if day else None
    return {'leads': result, 'more': len(rows) > limit}


def get_lead(request, user, lead):
    return lead_details(request, _lead(user, lead))


def list_email_templates(request, user):
    _leads(user)
    return {'templates': [
        {
            'key': template.key, 'name': template.name, 'subject': template.subject, 'body': template.body,
            'variables': templating.used_variables(template),
        }
        for template in EmailTemplate.objects.filter(is_active=True)
    ]}


def _draft_arg(subject, body):
    if subject is None and body is None:
        return None
    return {'subject': subject or '', 'body': body or ''}


def create_lead(request, user, draft_subject=None, draft_body=None, **data):
    draft = _draft_arg(draft_subject, draft_body)
    if draft is not None:
        data['draft'] = draft
    try:
        result = imports.import_lead(user, data)
    except PermissionDenied as error:
        raise ToolError(str(error)) from None
    except ValidationError as error:
        raise ToolError(error.messages[0]) from None
    if result['lead_id']:
        result['url'] = request.build_absolute_uri(reverse('lead_detail', args=[result['lead_id']]))
    return result


UPDATABLE = ('name', 'contact_name', 'email', 'phone', 'website', 'address', 'next_follow_up')


def update_lead(request, user, lead, labels=None, **changes):
    lead = _lead(user, lead)
    fields = []
    for name, value in changes.items():
        attribute = name
        if value is None:
            value = None if name == 'next_follow_up' else ''
        if name == 'name' and not (value or '').strip():
            raise ToolError('A lead needs a name.')
        setattr(lead, attribute, value.strip() if isinstance(value, str) else value)
        fields.append(attribute)
    try:
        lead.full_clean(exclude=['status', 'source', 'assignee', 'currency', 'client', 'created_by'])
    except ValidationError as error:
        raise ToolError('; '.join(f'{k}: {v[0]}' for k, v in error.message_dict.items())) from None
    lead.save(update_fields=[*fields, 'updated_at'])
    if labels is not None:
        lead.labels.set(imports._labels([name.strip()[:50] for name in labels if name.strip()]))
    return lead_details(request, lead)


def _draft_mailbox(lead, address):
    """The mailbox asked for, checked: a lead's emails all go from the mailbox its conversation is on."""
    from apps.crm.models import Mailbox

    mailbox = Mailbox.objects.filter(email__iexact=(address or '').strip()).first()
    if mailbox is None:
        names = ', '.join(Mailbox.objects.values_list('email', flat=True)) or 'none'
        raise ToolError(f'No connected mailbox {address}. Connected: {names}.')
    own = outbox.lead_mailbox(lead)
    if own is not None and own.pk != mailbox.pk:
        raise ToolError(f'This lead\'s conversation is on {own.email}; its emails go from there.')
    return mailbox


def save_lead_draft(request, user, lead, subject=None, body=None, template=None, variables=None,
                    from_mailbox=None):
    lead = _lead(user, lead)
    mailbox = _draft_mailbox(lead, from_mailbox) if from_mailbox else None
    if lead.do_not_contact:
        raise ToolError('This lead is marked Do not contact.')
    if not lead.email:
        raise ToolError('The lead has no email address. Add one with update_lead first.')
    draft = lead.messages.filter(state=ClientMessage.DRAFT).first()
    try:
        if template:
            if subject or body:
                raise ToolError('Send either template (with variables) or subject and body, not both.')
            chosen, values = imports._template({'template': template, 'variables': variables})
            if draft is None:
                draft = outbox.create_draft_from_template(lead, chosen, variables=values, user=user, via=_via(request))
            else:
                draft.variables = values
                outbox.apply_template(draft, chosen)
        else:
            if not (subject or '').strip() or not (body or '').strip():
                raise ToolError('Write a subject and a message, or name a template.')
            if draft is None:
                draft = outbox.create_draft(lead, subject=subject, body=body, user=user, via=_via(request))
            else:
                outbox.update_draft(draft, subject=subject, body=body)
        if mailbox is not None:
            outbox.update_draft(draft, mailbox=mailbox)
    except templating.MissingVariables as error:
        raise ToolError(f'The template needs values for: {", ".join(error.names)}.') from None
    except ValidationError as error:
        raise ToolError(error.messages[0]) from None
    return {'lead': lead.pk, 'draft': _draft(lead), 'url': _url(request, lead)}


def send_lead_draft(request, user, lead, when, send_after=outbox.KEEP):
    lead = _lead(user, lead)
    order = ('state', '-pk')  # 'draft' sorts before 'queued'
    if when in ('unqueue', 'skip'):
        order = ('-state', '-pk')  # the queued email first
    message = lead.messages.filter(state__in=(ClientMessage.DRAFT, ClientMessage.QUEUED)).order_by(*order).first()
    if message is None:
        raise ToolError('The lead has no draft and nothing queued. Write a draft with save_lead_draft first.')
    held = {} if send_after is outbox.KEEP else {'send_after': send_after}
    try:
        if when == 'now':
            outbox.send_draft_now(message, user=user)
            done = f'Sent to {message.recipients}.'
        elif when == 'unqueue':
            outbox.unqueue(message)
            done = 'Taken out of the queue: it is a draft again.'
        elif when == 'skip':
            outbox.skip(message)
            done = 'Skipped: it will not be sent.'
        elif when == 'first':
            outbox.queue(message, user=user, first=True, **held)
            done = 'Queued first: it goes out before the rest of the queue, in the next sending window.'
        elif message.state == ClientMessage.QUEUED and not held:
            done = 'It is in the queue already.'
        else:
            outbox.queue(message, user=user, **held)
            done = 'Queued: it goes out in the sending window, one email at a time.'
    except ValidationError as error:
        raise ToolError(error.messages[0]) from None
    message.refresh_from_db()
    if message.state == ClientMessage.QUEUED and message.send_after:
        done += f' It waits until {message.send_after.isoformat()}.'
    company = Company.load()
    if message.state == ClientMessage.QUEUED and outbox.is_paused(company):
        done += f' Sending is paused until {company.send_paused_until.isoformat()}.'
    return {'lead': lead.pk, 'state': message.state, 'result': done, 'subject': message.subject,
            'to': message.recipients, 'from_mailbox': message.mailbox.email if message.mailbox else None,
            'send_after': message.send_after.isoformat() if message.send_after else None,
            'url': _url(request, lead)}


def pause_sending(request, user, until):
    if not user.is_admin:
        raise ToolError('Only an admin can pause sending (Settings > Sending).')
    if until is not None and until <= outbox.local_today():
        raise ToolError('Pick a later day, or null to send again now.')
    company = Company.load()
    company.send_paused_until = until
    company.save(update_fields=['send_paused_until'])
    start = outbox.next_window_start(company)
    queued = ClientMessage.objects.filter(state=ClientMessage.QUEUED).count()
    return {
        'paused_until': until.isoformat() if until else None,
        'queued': queued,
        'next_window': start.isoformat(timespec='minutes') if start else None,
        'result': (f'Paused: nothing from the queue goes out before {until.isoformat()}; the queue keeps its order. '
                   'Replies still go out.' if until else 'Sending is on again.'),
    }


def _via(request):
    return current_name() or 'an app'


def move_lead(request, user, lead, status):
    lead = _lead(user, lead)
    try:
        services.move(lead, _status(status))
    except ValidationError as error:
        raise ToolError(error.messages[0]) from None
    return lead_summary(request, lead)


def add_lead_note(request, user, lead, text):
    lead = _lead(user, lead)
    if not text.strip():
        raise ToolError('Write the note first.')
    LeadNote.objects.create(lead=lead, body=text.strip(), author=user)
    lead.save(update_fields=['updated_at'])
    return {'lead': lead.pk, 'added': True, 'url': _url(request, lead)}


def mark_do_not_contact(request, user, lead, reason=''):
    lead = _lead(user, lead)
    imports.mark_do_not_contact(lead, reason=reason, user=user)
    return lead_summary(request, lead)


LEAD = Param('integer', 'Lead id (list_leads shows them).', required=True)
_LEAD_FIELDS = {
    'contact_name': Param('string', 'The person to talk to.', nullable=True),
    'email': Param('string', 'Email address.', nullable=True),
    'phone': Param('string', 'Phone number.', nullable=True),
    'website': Param('string', 'Website address.', nullable=True),
    'address': Param('string', 'Postal address (town, postcode…).', nullable=True),
}
ABOUT = Param('string', 'What we know about them: findings, what they need. Shown as "About" on a new lead.')

LEAD_TOOLS = [
    Tool(
        'list_leads', 'List leads',
        'Leads (companies or people we are talking to, not clients yet), most recently changed first. '
        'Open statuses only unless include_closed is true or a status is given.',
        (LEADS_READ,), list_leads, read_only=True,
        params={
            'text': Param('string', 'Words in the name, contact, email or website.'),
            'status': Param('string', 'Status name, like "New".'),
            'source': Param('string', 'Source name, like "Website".'),
            'label': Param('string', 'Label name.'),
            'include_closed': Param('boolean', 'Include Won and Lost leads.'),
            'limit': Param('integer', f'At most this many (default 25, max {LIST_LIMIT}).'),
            'queued': Param('boolean', 'Only leads with an email in the send queue; each row then has send_after.'),
        },
    ),
    Tool(
        'get_lead', 'Get a lead',
        'Everything about one lead: contact details, About, labels, status, latest notes, the email draft, '
        'and the latest emails sent and replies received. mailbox is our address the conversation is on '
        '(each email also says which of our mailboxes sent or received it); a reply always goes from it. '
        'null means nothing was sent yet: the first email goes from any outreach mailbox.',
        (LEADS_READ,), get_lead, read_only=True, params={'lead': LEAD},
    ),
    Tool(
        'create_lead', 'Add a lead',
        'Add a company as a lead, or update the one we have: a lead with the same website domain or email '
        'is reused (empty fields filled in, labels added, a different About kept as a note), never duplicated. '
        'Skipped (skipped is set, nothing changes) when the address is on the do-not-contact list, the lead is '
        'marked do not contact, or the company is a client already. New leads start in the status chosen in '
        'Settings > Lead statuses. Unknown labels and sources are created.',
        (LEADS_WRITE,), create_lead, idempotent=True,
        params={
            'name': Param('string', 'Company, or the person when there is no company.', required=True),
            **{name: Param(param.type, param.description) for name, param in _LEAD_FIELDS.items()},
            'about': ABOUT,
            'source': Param('string', 'Where it came from, like "Social audit".'),
            'labels': Param('string[]', 'Label names, like ["Tier 1"].'),
            'template': Param('string', 'Key of the email template for the first email (list_email_templates), '
                              'kept as a draft for the team to review. Not sent by create_lead.'),
            'variables': Param('object', 'Values for the template\'s own variables, like {"finding": "..."}. '
                               'company, first_name and website come from the lead.'),
            'draft_subject': Param('string', 'Instead of a template: subject of the first email, kept as a draft.'),
            'draft_body': Param('string', 'Instead of a template: text of the first email (plain text).'),
        },
    ),
    Tool(
        'update_lead', 'Update a lead',
        'Change fields of a lead; only the fields you pass change, null clears one. labels replaces all '
        'its labels. Use move_lead for the status. About is the team\'s own summary and is not changed '
        'here: add what you learn with add_lead_note.',
        (LEADS_WRITE,), update_lead,
        params={
            'lead': LEAD,
            'name': Param('string', 'Company or person.'),
            **_LEAD_FIELDS,
            'next_follow_up': Param('date', 'YYYY-MM-DD.', nullable=True),
            'labels': Param('string[]', 'All the labels it should have.'),
        },
    ),
    Tool(
        'save_lead_draft', 'Write the email draft for a lead',
        'Write or replace the email draft of a lead, from an email template (template + variables) or as '
        'your own subject and body. It is only a draft: the team reviews it in the app and decides to send it. '
        'It is not sent until someone sends it in the app or send_lead_draft is called. '
        'It goes from the mailbox the lead\'s conversation is on (get_lead mailbox), so a reply stays in the '
        'same thread from the same address; a lead with no emails yet goes from any outreach mailbox.',
        (LEADS_WRITE,), save_lead_draft, idempotent=True,
        params={
            'lead': LEAD,
            'template': Param('string', 'Key of an email template (list_email_templates).'),
            'variables': Param('object', 'Values for the template\'s variables, like {"finding": "..."}.'),
            'subject': Param('string', 'Without a template: the subject line.'),
            'body': Param('string', 'Without a template: the message, plain text. End it with {{signature}} '
                          'for the signature of the mailbox it goes from.'),
            'from_mailbox': Param('string', 'Only for a lead with no emails yet: send the first one from this '
                                  'connected mailbox, like "contact@videoftl.com". Refused when the lead\'s '
                                  'conversation is on another mailbox.'),
        },
    ),
    Tool(
        'send_lead_draft', 'Queue, send, hold or take back the email of a lead',
        'Send the lead\'s email draft (save_lead_draft writes it). when="queue" puts it in the send queue: it '
        'goes out in the sending window set in the app, one email at a time with a pause between them. '
        'when="first" puts it (or moves it) at the front of the queue, for someone waiting for an answer. '
        'when="now" sends it at once, also when it is queued already; use it only when the person asks or the '
        'lead is waiting for it. Sending cannot be undone. when="unqueue" takes the queued email out of the '
        'queue (a draft again); when="skip" drops the draft or queued email. send_after (YYYY-MM-DD, with queue '
        'or first) holds the email until that day, for follow-ups or someone out of office; with when="queue" on '
        'an email already queued it changes its day, null clears it. Leads marked do not contact are refused.',
        (LEADS_WRITE, LEADS_SEND), send_lead_draft,
        params={
            'lead': LEAD,
            'when': Param('string', '"queue", "first", "now", "unqueue" or "skip".', required=True,
                          enum=('queue', 'first', 'now', 'unqueue', 'skip')),
            'send_after': Param('date', 'Not before this day (YYYY-MM-DD, sending time zone). Null clears it.',
                                nullable=True),
        },
    ),
    Tool(
        'pause_sending', 'Pause the lead email queue until a day',
        'For holidays: nothing from the send queue goes out before this day, for every lead and mailbox; the '
        'queue keeps its order and sending starts again on that day. Replies sent with "now" still go. '
        'until=null turns sending on again. Admins only (Settings > Sending > Pause until).',
        (LEADS_SEND,), pause_sending, idempotent=True,
        params={'until': Param('date', 'First day sending is on again, YYYY-MM-DD; null: on now.',
                               required=True, nullable=True)},
    ),
    Tool(
        'list_email_templates', 'List email templates',
        'The active email templates for lead emails: key, subject, text and the variables each uses. '
        '{{x}} is a variable, {{#x}}...{{/x}} is shown only when x has a value, {a|b} picks one wording per lead.',
        (LEADS_READ,), list_email_templates, read_only=True,
    ),
    Tool(
        'move_lead', 'Move a lead to a status',
        'Move a lead to another column of the leads board. Won is only reached by converting the lead '
        'to a client in the app.',
        (LEADS_WRITE,), move_lead, idempotent=True,
        params={'lead': LEAD, 'status': Param('string', 'Status name, like "Contacted".', required=True)},
    ),
    Tool(
        'add_lead_note', 'Add a note to a lead',
        "Add a note to a lead, under the signed-in person's name, written as they would.",
        (LEADS_WRITE,), add_lead_note,
        params={'lead': LEAD, 'text': Param('string', 'The note.', required=True)},
    ),
    Tool(
        'mark_do_not_contact', 'Mark a lead do not contact',
        'Flag the lead as not to be contacted and put its email on the do-not-contact list. '
        'Only when the person asks or the lead asked not to be contacted.',
        (LEADS_WRITE,), mark_do_not_contact, idempotent=True,
        params={'lead': LEAD, 'reason': Param('string', 'Why, like "Asked to stop".')},
    ),
]

assert set(UPDATABLE) | {'labels', 'lead'} == set(LEAD_TOOLS[3].params)
