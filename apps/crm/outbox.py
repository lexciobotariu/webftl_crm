"""Emails to leads from a connected Gmail mailbox: drafts, the send queue, replies.

A draft (``ClientMessage`` in state draft) is reviewed on the lead's page and
then queued. ``run`` (the ``run_mailboxes`` command, every two minutes) sends
the queue inside the Settings > Sending window, one email per mailbox at a
time with a random gap, up to the daily limit, and reads new mail in the
threads the CRM started: replies, out-of-office answers and bounces.
"""
import base64
import datetime
import html
import random
import re
from email.message import EmailMessage
from email.utils import getaddresses, make_msgid, parseaddr
from types import SimpleNamespace
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.clients.models import ClientMessage

from . import templating
from .gmail import Gmail, GmailError
from .models import Company, Mailbox

OUTREACH_STATES = (ClientMessage.DRAFT, ClientMessage.QUEUED, ClientMessage.SENT, ClientMessage.RECEIVED)
QUOTE_START = re.compile(r'^(On .+ wrote:|-----\s*Original Message\s*-----|From: .+)$', re.IGNORECASE)


# --- Drafts --------------------------------------------------------------------


def lead_mailbox(lead):
    """The mailbox the lead's conversation is on, or None: any mailbox in the outreach pool may send next."""
    if lead is None:
        return None
    if lead.send_from_id:
        return lead.send_from
    last = lead.messages.filter(mailbox__isnull=False, state__in=(ClientMessage.SENT, ClientMessage.RECEIVED))
    last = last.select_related('mailbox').order_by('-pk').first()
    return last.mailbox if last else None


def pick_mailbox(lead=None, company=None):
    """For an email that goes now: the lead's mailbox, else the pool's one with the most room today."""
    own = lead_mailbox(lead)
    if own is not None:
        return own
    boxes = Mailbox.pool()
    if not boxes:
        return None
    company = company or Company.load()
    return max(boxes, key=lambda box: box.limit(company) - sent_today(box, company))


def _pin(lead, mailbox):
    """After its first email the lead stays on that mailbox, so follow-ups keep the thread."""
    if lead is not None and not lead.send_from_id:
        type(lead).objects.filter(pk=lead.pk, send_from__isnull=True).update(send_from=mailbox)
        lead.send_from = mailbox


def create_draft(lead, *, subject, body, user=None, via=''):
    """A new draft to the lead. Refused when one is open already."""
    if lead.messages.filter(state=ClientMessage.DRAFT).exists():
        raise ValidationError('This lead has a draft already.')
    return ClientMessage.objects.create(
        lead=lead, client=lead.client, kind=ClientMessage.EMAIL, state=ClientMessage.DRAFT,
        subject=subject.strip()[:255], body=body.strip(), recipients=lead.email,
        author=user, created_via=via[:100], mailbox=lead_mailbox(lead),
    )


def create_draft_from_template(lead, template, *, variables=None, user=None, via=''):
    """A draft written from ``template``. Raises MissingVariables or ValidationError."""
    subject, body = templating.render_for_lead(template, lead, variables)
    message = create_draft(lead, subject=subject, body=body, user=user, via=via)
    message.template = template
    message.variables = variables or {}
    message.save(update_fields=['template', 'variables', 'updated_at'])
    return message


def apply_template(message, template):
    """Rewrite a draft from ``template`` (None: keep the text, forget the template)."""
    if message.state != ClientMessage.DRAFT:
        raise ValidationError('Only a draft can be changed.')
    if template is not None:
        try:
            message.subject, message.body = templating.render_for_lead(template, message.lead, message.variables)
        except templating.MissingVariables as error:
            raise ValidationError(f'{template.name} needs a value for: {", ".join(error.names)}.') from None
    message.template = template
    message.template_edited = False
    message.save(update_fields=['subject', 'body', 'template', 'template_edited', 'updated_at'])
    return message


def rerender_drafts(template):
    """After a template changed: rewrite its drafts nobody edited. Returns how many changed."""
    changed = 0
    for message in template.messages.filter(state=ClientMessage.DRAFT, template_edited=False).select_related('lead'):
        if message.lead is None:
            continue
        try:
            apply_template(message, template)
            changed += 1
        except ValidationError:
            continue  # a variable it now needs is missing: keep the old text
    return changed


UNCHANGED = object()


def update_draft(message, *, subject=None, body=None, recipients=None, mailbox=UNCHANGED):
    """``mailbox``: a Mailbox, or None for any outreach mailbox."""
    if message.state != ClientMessage.DRAFT:
        raise ValidationError('Only a draft can be changed.')
    fields = []
    for name, value in (('subject', subject), ('body', body), ('recipients', recipients)):
        if value is not None:
            value = value.strip()[:255] if name != 'body' else value.strip()
            if name in ('subject', 'body') and message.template_id and value != getattr(message, name):
                message.template_edited = True
                fields.append('template_edited')
            setattr(message, name, value)
            fields.append(name)
    if mailbox is not UNCHANGED:
        message.mailbox = mailbox
        fields.append('mailbox')
    message.save(update_fields=[*dict.fromkeys(fields), 'updated_at'])
    return message


def _check_sendable(message, lead):
    from apps.leads.imports import blocked_entry, email_domain

    if not message.subject.strip() or not message.body.strip():
        raise ValidationError('Write a subject and a message first.')
    addresses = [address for _name, address in getaddresses([message.recipients]) if address]
    if not addresses:
        raise ValidationError('The lead has no email address.')
    if lead is not None and lead.do_not_contact:
        raise ValidationError('This lead is marked Do not contact.')
    for address in addresses:
        if blocked_entry(address, email_domain(address)):
            raise ValidationError(f'{address} is on the Do not contact list.')
    if (message.mailbox or lead_mailbox(lead)) is None and not Mailbox.objects.exists():
        raise ValidationError('Connect a mailbox in Settings > Mailboxes first.')


KEEP = object()


def local_today(company=None, now=None):
    """Today in the Settings > Sending time zone (send_after and the pause are such days)."""
    company = company or Company.load()
    return (now or timezone.now()).astimezone(company_zone(company)).date()


def _check_send_after(day):
    if day is not None and day < local_today():
        raise ValidationError('Pick today or a later day.')


def queue(message, *, user, first=False, send_after=KEEP):
    """Put a draft in the send queue (``first``: at the front, so it goes out first in the next window).

    A queued email with ``first`` moves to the front. ``send_after`` (a date, or None to
    clear it) holds it until that day; left out, a queued email keeps its day.
    """
    if send_after is not KEEP:
        _check_send_after(send_after)
    if message.state == ClientMessage.QUEUED and (first or send_after is not KEEP):
        fields = ['updated_at']
        if first:
            message.send_first = True
            fields.append('send_first')
        if send_after is not KEEP:
            message.send_after = send_after
            fields.append('send_after')
        message.save(update_fields=fields)
        return message
    if message.state != ClientMessage.DRAFT:
        raise ValidationError('Only a draft can be queued.')
    _check_sendable(message, message.lead)
    message.state = ClientMessage.QUEUED
    message.queued_at = timezone.now()
    message.send_first = first
    message.send_after = None if send_after is KEEP else send_after
    message.author = message.author or user
    message.mailbox = message.mailbox or lead_mailbox(message.lead)
    message.save(update_fields=[
        'state', 'queued_at', 'send_first', 'send_after', 'author', 'mailbox', 'updated_at',
    ])
    return message


def skip(message):
    if message.state not in (ClientMessage.DRAFT, ClientMessage.QUEUED):
        raise ValidationError('Only a draft or a queued email can be skipped.')
    message.state = ClientMessage.SKIPPED
    message.save(update_fields=['state', 'updated_at'])
    return message


def unqueue(message):
    """Back to draft, while it has not gone out."""
    if message.state != ClientMessage.QUEUED:
        raise ValidationError('It is not in the queue.')
    message.state = ClientMessage.DRAFT
    message.send_first = False
    message.send_after = None
    message.save(update_fields=['state', 'send_first', 'send_after', 'updated_at'])
    return message


# --- Sending -------------------------------------------------------------------


def _thread_of(lead):
    """The Gmail thread of the lead's latest email, to answer in it."""
    if lead is None:
        return None
    return (
        lead.messages.exclude(gmail_thread_id='').filter(state__in=(ClientMessage.SENT, ClientMessage.RECEIVED))
        .order_by('-pk').first()
    )


def build_mime(message, mailbox, previous=None):
    company = Company.load()
    mime = EmailMessage()
    mime['From'] = mailbox.sender
    mime['To'] = message.recipients
    mime['Subject'] = message.subject
    domain = mailbox.email.rsplit('@', 1)[-1]
    mime['Message-ID'] = message.message_id_header or make_msgid(domain=domain)
    mime['List-Unsubscribe'] = f'<mailto:{mailbox.email}?subject=unsubscribe>'
    if previous is not None:
        reference = previous.message_id_header
        if reference:
            mime['In-Reply-To'] = reference
            mime['References'] = reference
    body = message.body
    footer = company.email_footer.strip()
    if footer and footer not in body:
        # Who sends it (Settings > Sending), as UK law asks of business email.
        body = f'{body}\n\n--\n{footer}'
    mime.set_content(body)
    return mime


def send_now(message, gmail=None):
    """Send ``message`` (queued, or a reply) through its mailbox. Returns it; raises GmailError."""
    mailbox = message.mailbox or pick_mailbox(message.lead)
    if mailbox is None:
        raise GmailError('No mailbox connected.')
    gmail = gmail or Gmail(mailbox)
    previous = _thread_of(message.lead)
    message.body = templating.sign(message.body, mailbox.signature)
    mime = build_mime(message, mailbox, previous)
    result = gmail.send(bytes(mime), previous.gmail_thread_id if previous else '')
    try:
        gmail.add_label(result['id'], mailbox.label_id)
    except GmailError:
        pass  # the label is a convenience; the email went out
    message.mailbox = mailbox
    message.state = ClientMessage.SENT
    message.sent_at = timezone.now()
    message.gmail_id = result.get('id', '')
    message.gmail_thread_id = result.get('threadId', '')
    message.message_id_header = mime['Message-ID']
    message.error = ''
    message.save(update_fields=[
        'mailbox', 'body', 'state', 'sent_at', 'gmail_id', 'gmail_thread_id', 'message_id_header', 'error', 'updated_at',
    ])
    if message.lead_id:
        from apps.leads.models import LeadStatus

        _pin(message.lead, mailbox)
        message.lead.move_on(LeadStatus.SENT)
    return message


def send_draft_now(message, *, user):
    """Send a draft or a queued email at once, outside the queue, the window and the gap.

    It counts towards the mailbox's daily limit (so the queue sends fewer that day)
    but goes out even when the limit is reached. Do not contact still applies.
    """
    with transaction.atomic():
        locked = ClientMessage.objects.select_for_update().filter(
            pk=message.pk, state__in=(ClientMessage.DRAFT, ClientMessage.QUEUED),
        ).first()
        if locked is None:
            raise ValidationError('It has gone out already, or it is no longer a draft.')
        _check_sendable(locked, locked.lead)
        locked.author = locked.author or user
        locked.mailbox = locked.mailbox or pick_mailbox(locked.lead)
        locked.queued_at = locked.queued_at or timezone.now()
        locked.state = ClientMessage.QUEUED
        locked.save(update_fields=['author', 'mailbox', 'queued_at', 'state', 'updated_at'])
        # Sent while the row is locked, so the queue runner cannot send it too.
        try:
            send_now(locked)
            return locked
        except GmailError as error:
            failure = str(error)
    locked.state = ClientMessage.FAILED
    locked.error = failure
    locked.save(update_fields=['state', 'error', 'updated_at'])
    raise ValidationError(f'Gmail did not take it: {failure}')


def reply(lead, *, user, body, subject=''):
    """Answer at once, in the lead's thread (not through the queue)."""
    previous = _thread_of(lead)
    if not subject:
        base = previous.subject if previous else ''
        subject = base if base.lower().startswith('re:') else f'Re: {base}'.strip()
    to = lead.email
    if previous is not None and previous.is_received:
        to = parseaddr(previous.sender)[1] or to
    message = ClientMessage(
        lead=lead, client=lead.client, kind=ClientMessage.EMAIL, state=ClientMessage.QUEUED,
        subject=subject[:255], body=body.strip(), recipients=to, author=user,
        mailbox=(previous.mailbox if previous and previous.mailbox else pick_mailbox(lead)),
    )
    _check_sendable(message, lead)
    message.save()
    try:
        return send_now(message)
    except GmailError as error:
        message.state = ClientMessage.FAILED
        message.error = str(error)
        message.save(update_fields=['state', 'error', 'updated_at'])
        raise


def company_zone(company):
    try:
        return ZoneInfo(company.send_timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo('UTC')


def is_paused(company, now=None):
    """Sending paused (Settings > Sending > Pause until) on this day."""
    return bool(company.send_paused_until) and local_today(company, now) < company.send_paused_until


def in_window(company, now=None):
    if is_paused(company, now):
        return False
    local = (now or timezone.now()).astimezone(company_zone(company))
    days = {int(day) for day in company.send_days.split(',') if day.strip().isdigit()}
    return local.weekday() in days and company.send_start <= local.time() < company.send_end


def next_window_start(company, now=None, not_before=None):
    """When sending can next start (on ``not_before`` or later: a day), for the lead page."""
    zone = company_zone(company)
    local = (now or timezone.now()).astimezone(zone)
    days = {int(day) for day in company.send_days.split(',') if day.strip().isdigit()}
    if not days:
        return None
    first = local.date()
    for later in (company.send_paused_until if is_paused(company, now) else None, not_before):
        if later and later > first:
            first = later
    for offset in range(8):
        day = first + datetime.timedelta(days=offset)
        if day.weekday() not in days:
            continue
        start = datetime.datetime.combine(day, company.send_start, tzinfo=zone)
        end = datetime.datetime.combine(day, company.send_end, tzinfo=zone)
        if local < end:
            return max(start, local)
    return None


def sent_today(mailbox, company, now=None):
    """Queued emails sent today from ``mailbox`` (replies you write do not count)."""
    zone = company_zone(company)
    local = (now or timezone.now()).astimezone(zone)
    start = datetime.datetime.combine(local.date(), datetime.time(0), tzinfo=zone)
    return ClientMessage.objects.filter(
        mailbox=mailbox, state=ClientMessage.SENT, sent_at__gte=start, queued_at__isnull=False,
    ).count()


def _next_in_queue(mailbox, in_pool, today):
    """The next queued email ``mailbox`` may send: its own leads', and when it is in the
    outreach pool, the shared queue (emails to leads not on any mailbox yet). Emails held
    to a later day (send_after) wait."""
    queued = ClientMessage.objects.filter(state=ClientMessage.QUEUED).select_related('lead', 'lead__status')
    queued = queued.filter(Q(send_after__isnull=True) | Q(send_after__lte=today))
    mine = Q(mailbox=mailbox) | Q(mailbox__isnull=True, lead__send_from=mailbox)
    if in_pool:
        mine |= Q(mailbox__isnull=True, lead__send_from__isnull=True)
    queued = queued.filter(mine)
    return queued.order_by('-send_first', 'queued_at', 'pk').first()


def send_queue(now=None):
    """Send what may go now: one email per mailbox. Returns how many went out."""
    company = Company.load()
    now = now or timezone.now()
    if not in_window(company, now):
        return 0
    sent = 0
    today = local_today(company, now)
    pool = {box.pk for box in Mailbox.pool()}
    for mailbox in Mailbox.objects.all():
        if mailbox.next_send_at and mailbox.next_send_at > now:
            continue
        if sent_today(mailbox, company, now) >= mailbox.limit(company):
            continue
        with transaction.atomic():
            message = _next_in_queue(mailbox, mailbox.pk in pool, today)
            if message is None:
                continue
            message = ClientMessage.objects.select_for_update(skip_locked=True).filter(
                pk=message.pk, state=ClientMessage.QUEUED,
            ).first()
            if message is None:
                continue
            try:
                _check_sendable(message, message.lead)
            except ValidationError as error:
                message.state = ClientMessage.SKIPPED
                message.error = error.messages[0]
                message.save(update_fields=['state', 'error', 'updated_at'])
                continue
            message.mailbox = mailbox
            try:
                send_now(message)
                sent += 1
            except GmailError as error:
                message.state = ClientMessage.FAILED
                message.error = str(error)
                message.save(update_fields=['state', 'error', 'mailbox', 'updated_at'])
                mailbox.last_error = str(error)
            low, high = mailbox.gap(company)
            mailbox.next_send_at = now + datetime.timedelta(seconds=random.randint(low * 60, max(low, high) * 60))
            mailbox.save(update_fields=['next_send_at', 'last_error'])
    return sent


# --- Reading replies -----------------------------------------------------------


def _header(payload, name):
    for header in payload.get('headers', []):
        if header.get('name', '').lower() == name.lower():
            return header.get('value', '')
    return ''


def _decode(data):
    return base64.urlsafe_b64decode(data + '=' * (-len(data) % 4)).decode('utf-8', errors='replace')


def _body_text(payload):
    """The plain text of a Gmail message payload (HTML stripped when there is no text part)."""
    plain, rich = [], []

    def walk(part):
        mime = part.get('mimeType', '')
        data = part.get('body', {}).get('data')
        if data and mime == 'text/plain':
            plain.append(_decode(data))
        elif data and mime == 'text/html':
            rich.append(_decode(data))
        for child in part.get('parts', []) or []:
            walk(child)

    walk(payload)
    if plain:
        return plain[0]
    if rich:
        text = re.sub(r'(?is)<(script|style).*?</\1>', '', rich[0])
        text = re.sub(r'(?i)<br\s*/?>|</p>|</div>', '\n', text)
        return html.unescape(re.sub(r'<[^>]+>', '', text))
    return ''


def strip_quoted(text):
    """The new part of a reply, without the quoted email under it."""
    lines = []
    for line in text.replace('\r\n', '\n').split('\n'):
        if QUOTE_START.match(line.strip()) or line.startswith('>'):
            break
        lines.append(line)
    return '\n'.join(lines).strip() or text.strip()


BOUNCE_SUBJECTS = (
    'undelivered mail', 'undeliverable', 'delivery status notification', 'mail delivery failed',
    'delivery failure', 'returned mail', 'message blocked', 'failure notice',
)


def _is_bounce(payload, sender):
    address = parseaddr(sender)[1].lower()
    subject = _header(payload, 'Subject').lower()
    return (
        address.startswith(('mailer-daemon@', 'postmaster@'))
        or 'report-type=delivery-status' in _header(payload, 'Content-Type').lower()
        or subject.lstrip('* ').startswith(BOUNCE_SUBJECTS)
    )


def _is_auto_reply(payload, subject):
    auto = _header(payload, 'Auto-Submitted').lower()
    precedence = _header(payload, 'Precedence').lower()
    return (
        (auto and auto != 'no')
        or precedence in ('auto_reply', 'bulk', 'junk')
        or bool(_header(payload, 'X-Autoreply') or _header(payload, 'X-Autorespond'))
        or subject.lower().startswith(('automatic reply', 'auto:', 'out of office', 'autoreply'))
    )


def _record(mailbox, gmail, data, known, backfill=False):
    """Store one new Gmail message to or from a lead. Returns the ClientMessage or None.

    ``backfill``: an older message brought in once; a reply is stored as read.
    """
    from apps.leads.imports import block
    from apps.leads.models import LeadStatus

    payload = data.get('payload', {})
    anchor = known[data['threadId']]
    sender = _header(payload, 'From')
    subject = _header(payload, 'Subject')
    outgoing = 'SENT' in data.get('labelIds', []) or parseaddr(sender)[1].lower() == mailbox.email.lower()
    received_at = timezone.now()
    if data.get('internalDate'):
        received_at = datetime.datetime.fromtimestamp(int(data['internalDate']) / 1000, tz=datetime.UTC)
    message = ClientMessage(
        lead=anchor.lead, client=anchor.client, kind=ClientMessage.EMAIL, mailbox=mailbox,
        subject=subject[:255], body=strip_quoted(_body_text(payload)), sender=sender[:255],
        recipients=_header(payload, 'To')[:500], gmail_id=data['id'], gmail_thread_id=data['threadId'],
        message_id_header=_header(payload, 'Message-ID')[:255],
    )
    if outgoing:
        # Lex answered from Gmail itself: it belongs to the conversation too.
        message.state = ClientMessage.SENT
        message.sent_at = received_at
    else:
        message.state = ClientMessage.RECEIVED
        message.is_bounce = _is_bounce(payload, sender)
        # An unsubscribe is sent by the mail app (Apple Mail marks it Auto-Submitted), but it is a request.
        message.is_auto_reply = (
            not message.is_bounce and not _is_unsubscribe(subject) and _is_auto_reply(payload, subject)
        )
        if backfill:
            message.read_at = timezone.now()
    message.save()
    ClientMessage.objects.filter(pk=message.pk).update(created_at=received_at)
    if anchor.lead is not None:
        _pin(anchor.lead, mailbox)
    try:
        gmail.add_label(data['id'], mailbox.label_id)
    except GmailError:
        pass
    lead = anchor.lead
    if message.is_bounce:
        anchor_sent = (
            ClientMessage.objects.filter(gmail_thread_id=data['threadId'], state=ClientMessage.SENT)
            .order_by('-pk').first()
        )
        if anchor_sent is not None:
            anchor_sent.state = ClientMessage.FAILED
            anchor_sent.error = 'Bounced: the address does not take mail.'
            anchor_sent.save(update_fields=['state', 'error', 'updated_at'])
            for _name, address in getaddresses([anchor_sent.recipients]):
                block(address, reason='Bounced')
        if lead is not None:
            _bounced(lead)
    elif message.state == ClientMessage.RECEIVED and not message.is_auto_reply and lead is not None:
        if _is_unsubscribe(subject) or _is_unsubscribe_reply(message.body):
            _unsubscribe(lead)
        else:
            lead.move_on(LeadStatus.REPLIED)
    elif message.state == ClientMessage.SENT and lead is not None:
        lead.move_on(LeadStatus.SENT)  # written in Gmail itself
    return message


# --- Any email with a lead, not only in the CRM's threads ---------------------------

SKIPPED_LABELS = {'DRAFT', 'SPAM', 'TRASH'}


class LeadFinder:
    """Finds the lead an email is with, by the lead's exact email address (From, To or Cc)."""

    def __init__(self):
        from apps.leads.models import Lead

        self.own_addresses = {address.lower() for address in Mailbox.objects.values_list('email', flat=True)}
        self.by_email = {}
        for lead in Lead.objects.exclude(email='').select_related('status', 'client').order_by('pk'):
            self.by_email.setdefault(lead.email.strip().lower(), lead)

    def __bool__(self):
        return bool(self.by_email)

    def lead_for(self, headers):
        for _name, address in getaddresses([headers.get('From', ''), headers.get('To', ''), headers.get('Cc', '')]):
            address = address.lower()
            if address and address not in self.own_addresses and address in self.by_email:
                return self.by_email[address]
        return None


def _anchor(lead):
    return SimpleNamespace(lead=lead, client=lead.client)


BOUNCED = ('Bounced', '#ef4444', 'Email bounced', 'Skipped: an earlier email bounced.')
UNSUBSCRIBED = ('Unsubscribed', '#f97316', 'Unsubscribed', 'Skipped: they unsubscribed.')


def _close(lead, how):
    """Stop contacting the lead: its label, Do not contact, Lost while it is open, drafts and queued skipped."""
    from apps.leads.imports import mark_do_not_contact
    from apps.leads.models import LeadLabel, LeadStatus

    name, color, reason, skipped = how
    label = LeadLabel.objects.filter(name__iexact=name).first() or LeadLabel.objects.create(
        name=name, color=color, position=LeadLabel.objects.count(),
    )
    lead.labels.add(label)
    if not lead.do_not_contact:
        mark_do_not_contact(lead, reason=reason)
    lost = LeadStatus.first_of(LeadStatus.LOST)
    if lost is not None and lead.status.is_open and not lead.is_converted:
        lead.status = lost
        lead.lost_reason = lead.lost_reason or reason
        lead.save(update_fields=['status', 'lost_reason', 'updated_at'])
    for draft in lead.messages.filter(state__in=(ClientMessage.DRAFT, ClientMessage.QUEUED)):
        draft.state = ClientMessage.SKIPPED
        draft.error = skipped
        draft.save(update_fields=['state', 'error', 'updated_at'])


def _bounced(lead):
    _close(lead, BOUNCED)


def _is_unsubscribe(subject):
    """The mail an "Unsubscribe" link sends (Gmail, Apple Mail; our List-Unsubscribe header): subject "unsubscribe"."""
    return subject.strip().lower().startswith('unsubscribe')


STOP_WORDS = {'unsubscribe'}


def _is_unsubscribe_reply(body):
    """A short reply that only says "unsubscribe", as the email footer asks.

    Only a short answer counts, so "how do I unsubscribe from your newsletter?" stays a reply.
    """
    lines = [line.strip() for line in (body or '').split('\n') if line.strip()]
    if not lines or len(lines) > 3 or len(' '.join(lines)) > 120:
        return False
    first = re.sub(r'[^\w\s-]', '', lines[0].lower()).strip()
    return first in STOP_WORDS


def _unsubscribe(lead):
    _close(lead, UNSUBSCRIBED)


def sync_unsubscribes(mailbox, gmail):
    """Unsubscribe requests come as new mail, outside the CRM's threads: find them by subject.

    Only the sender of a lead is acted on: the lead is marked Do not contact and the
    request is kept on it. Returns how many were stored.
    """
    from apps.leads.models import Lead

    stored = 0
    found = gmail.search('subject:unsubscribe newer_than:3d -in:sent')
    seen = set(ClientMessage.objects.filter(gmail_id__in=[item['id'] for item in found]).values_list('gmail_id', flat=True))
    for item in found:
        if item['id'] in seen:
            continue
        try:
            data = gmail.message(item['id'])
        except GmailError as error:
            if error.status == 404:
                continue
            raise
        payload = data.get('payload', {})
        subject = _header(payload, 'Subject')
        address = parseaddr(_header(payload, 'From'))[1].lower()
        if not address or not _is_unsubscribe(subject):
            continue
        leads = list(Lead.objects.filter(email__iexact=address).order_by('pk'))
        if not leads:
            continue
        known = {data['threadId']: SimpleNamespace(lead=leads[0], client=leads[0].client)}
        _record(mailbox, gmail, data, known)
        for lead in leads[1:]:
            _unsubscribe(lead)
        stored += 1
    return stored


def sync_mailbox(mailbox, gmail=None):
    """Read new mail with leads: in the CRM's threads, and any other email from or to a lead.

    Returns how many messages were stored.
    """
    gmail = gmail or Gmail(mailbox)
    if not mailbox.history_id:
        mailbox.history_id = str(gmail.profile()['historyId'])
        mailbox.last_synced_at = timezone.now()
        mailbox.save(update_fields=['history_id', 'last_synced_at'])
        return 0
    try:
        added, latest = gmail.history(mailbox.history_id)
    except GmailError as error:
        if error.status != 404:
            raise
        # Too old for Gmail to answer: start again from now.
        added, latest = [], str(gmail.profile()['historyId'])
    thread_ids = {item['threadId'] for item in added}
    known = {}
    if thread_ids:
        for anchor in (
            ClientMessage.objects.filter(gmail_thread_id__in=thread_ids, mailbox=mailbox)
            .select_related('lead', 'lead__status').order_by('pk')
        ):
            known.setdefault(anchor.gmail_thread_id, anchor)
    stored = 0
    seen = set(ClientMessage.objects.filter(gmail_id__in=[item['id'] for item in added]).values_list('gmail_id', flat=True))
    finder = None
    for item in added:
        if item['id'] in seen or SKIPPED_LABELS & set(item.get('labelIds') or ()):
            continue
        if item['threadId'] not in known:
            finder = finder if finder is not None else LeadFinder()
            if not finder:
                continue
            try:
                lead = finder.lead_for(gmail.headers(item['id']))
            except GmailError as error:
                if error.status == 404:
                    continue
                raise
            if lead is None:
                continue
            known[item['threadId']] = _anchor(lead)
        seen.add(item['id'])
        try:
            data = gmail.message(item['id'])
        except GmailError as error:
            if error.status == 404:
                continue  # deleted before we got to it
            raise
        if _record(mailbox, gmail, data, known):
            stored += 1
    stored += sync_unsubscribes(mailbox, gmail)
    mailbox.history_id = str(latest)
    mailbox.last_synced_at = timezone.now()
    mailbox.last_error = ''
    mailbox.save(update_fields=['history_id', 'last_synced_at', 'last_error'])
    return stored


def backfill(mailbox, *, days=90, gmail=None, leads=None):
    """Bring in the older emails from and to each lead's address (once, by hand). Returns how many were stored."""
    from apps.leads.models import Lead

    gmail = gmail or Gmail(mailbox)
    stored = 0
    leads = leads if leads is not None else Lead.objects.exclude(email='').select_related('client').order_by('pk')
    for lead in leads:
        address = lead.email.strip().lower()
        if not address:
            continue
        found = gmail.search(
            f'{{from:{address} to:{address} cc:{address}}} newer_than:{days}d -in:drafts -in:spam -in:trash',
        )
        seen = set(ClientMessage.objects.filter(gmail_id__in=[item['id'] for item in found]).values_list('gmail_id', flat=True))
        for item in reversed(found):  # oldest first
            if item['id'] in seen:
                continue
            try:
                data = gmail.message(item['id'])
            except GmailError as error:
                if error.status == 404:
                    continue
                raise
            if _record(mailbox, gmail, data, {data['threadId']: _anchor(lead)}, backfill=True):
                stored += 1
    return stored


def run(now=None):
    """Read every mailbox, then send what the queue allows. For the run_mailboxes command."""
    report = {'received': 0, 'sent': 0, 'errors': []}
    for mailbox in Mailbox.objects.all():
        try:
            report['received'] += sync_mailbox(mailbox)
        except GmailError as error:
            mailbox.last_error = str(error)
            mailbox.save(update_fields=['last_error'])
            report['errors'].append(f'{mailbox.email}: {error}')
    report['sent'] = send_queue(now)
    return report

