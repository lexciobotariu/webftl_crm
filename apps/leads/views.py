"""Leads: a list and a board, one page per lead, notes, and "Convert to client".

Everything needs the Leads module (``access_leads``); everyone with it sees
every lead. Estimates for a lead also need the invoices permissions, and
converting needs ``clients_create``. Deleting a lead is for admins.
"""
import json
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_permission
from apps.clients.models import ClientMessage

from . import imports, services
from .forms import ConvertForm, LeadForm, LeadNoteForm
from .models import LeadLabel, LeadNote, LeadSource, LeadStatus

LEADS_PER_PAGE = 25
# Won and Lost columns of the board show the last month only; the list has them all.
CLOSED_ON_BOARD = timedelta(days=30)
VIEWS = ('board', 'list')


def _redirect(url):
    response = HttpResponse('')
    response['HX-Redirect'] = url
    return response


def _lead_or_404(user, pk):
    return get_object_or_404(services.visible_leads(user), pk=pk)


def _save_lead(form, user):
    """Save the drawer's form. Ticking Do not contact also puts the lead's email on the list."""
    was_blocked = form.instance.pk is not None and type(form.instance).objects.filter(
        pk=form.instance.pk, do_not_contact=True,
    ).exists()
    lead = form.save(commit=False)
    if lead.created_by_id is None and lead.pk is None:
        lead.created_by = user
    lead.save()
    form.save_m2m()
    if lead.do_not_contact and not was_blocked:
        imports.mark_do_not_contact(lead, reason=lead.do_not_contact_reason, user=user)
    elif not lead.do_not_contact and lead.do_not_contact_at:
        lead.do_not_contact_at = None
        lead.save(update_fields=['do_not_contact_at'])
    return lead


def _filtered(request, leads):
    """The toolbar filters: text, source, assignee ('me', 'none' or an id), follow-up due."""
    query = request.GET.get('q', '').strip()[:100]
    if query:
        leads = leads.filter(
            Q(name__icontains=query) | Q(contact_name__icontains=query) | Q(email__icontains=query)
        )
    source = request.GET.get('source', '')
    if source.isdigit():
        leads = leads.filter(source_id=source)
    label = request.GET.get('label', '')
    if label.isdigit():
        leads = leads.filter(labels__id=label)
    assignee = request.GET.get('assignee', '')
    if assignee == 'me':
        leads = leads.filter(assignee=request.user)
    elif assignee == 'none':
        leads = leads.filter(assignee__isnull=True)
    elif assignee.isdigit():
        leads = leads.filter(assignee_id=assignee)
    if request.GET.get('follow_up') == 'due':
        leads = leads.filter(next_follow_up__lte=timezone.localdate(), client__isnull=True)
    if request.GET.get('email') == 'draft':
        leads = leads.filter(messages__state=ClientMessage.DRAFT, client__isnull=True).distinct()
    elif request.GET.get('email') == 'unread':
        leads = leads.filter(
            messages__state=ClientMessage.RECEIVED, messages__read_at__isnull=True,
            messages__is_bounce=False, messages__is_auto_reply=False,
        ).distinct()
    return leads, query


def _totals(leads):
    """Estimated value per currency, never added across currencies. Each has ``currency`` and ``amount``."""
    sums = defaultdict(Decimal)
    shapes = {}
    for lead in leads:
        if lead.value is None or lead.currency is None:
            continue
        sums[lead.currency.code] += lead.value
        shapes[lead.currency.code] = lead.currency
    return [SimpleNamespace(code=code, currency=shapes[code], amount=amount) for code, amount in sorted(sums.items())]


@login_required
@require_permission('access_leads')
def lead_list(request):
    """The board (default) or the list, with the same filters. ``?view=list`` picks the list."""
    view = request.GET.get('view', 'board')
    if view not in VIEWS:
        view = 'board'
    leads, query = _filtered(request, services.visible_leads(request.user))
    statuses = list(LeadStatus.objects.all())
    context = {
        'view': view,
        'query': query,
        'statuses': statuses,
        'sources': LeadSource.objects.all(),
        'assignee': request.GET.get('assignee', ''),
        'source': request.GET.get('source', ''),
        'labels': LeadLabel.objects.all(),
        'label': request.GET.get('label', ''),
        'follow_up': request.GET.get('follow_up', ''),
        'email': request.GET.get('email', ''),
        'today': timezone.localdate(),
        'can_estimate': request.user.has_app_permission('access_invoices')
        and request.user.has_app_permission('invoices_create'),
    }
    if view == 'board':
        since = timezone.now() - CLOSED_ON_BOARD
        on_board = leads.filter(Q(status__kind=LeadStatus.OPEN) | Q(updated_at__gte=since)).order_by(
            'next_follow_up', '-created_at',
        )
        by_status = defaultdict(list)
        for lead in on_board:
            by_status[lead.status_id].append(lead)
        context['columns'] = [
            {'status': status, 'leads': by_status[status.pk], 'totals': _totals(by_status[status.pk])}
            for status in statuses
        ]
    else:
        status = request.GET.get('status', 'open')
        if status == 'open':
            leads = leads.filter(status__kind=LeadStatus.OPEN)
        elif status.isdigit():
            leads = leads.filter(status_id=status)
        else:
            status = 'all'
        leads = leads.order_by('-created_at', '-pk')
        page_obj = Paginator(leads, LEADS_PER_PAGE).get_page(request.GET.get('page', 1))
        context.update(
            leads=page_obj, page_obj=page_obj, total_count=page_obj.paginator.count, status=status,
            totals=_totals(leads),
        )
    return render(request, 'leads/lead_list.html', context)


@login_required
@require_permission('access_leads')
def lead_create(request):
    if request.method == 'POST':
        form = LeadForm(request.POST)
        if form.is_valid():
            lead = _save_lead(form, request.user)
            return _redirect(reverse('lead_detail', args=[lead.pk]))
    else:
        initial = {'assignee': request.user.pk}
        raw_status = request.GET.get('status', '')
        if raw_status.isdigit():
            initial['status'] = raw_status
        form = LeadForm(initial=initial)
    return render(request, 'leads/partials/lead_drawer.html', {'form': form, 'lead': None})


@login_required
@require_permission('access_leads')
def lead_edit(request, pk):
    lead = _lead_or_404(request.user, pk)
    if request.method == 'POST':
        form = LeadForm(request.POST, instance=lead)
        if form.is_valid():
            _save_lead(form, request.user)
            return _redirect(reverse('lead_detail', args=[lead.pk]))
    else:
        form = LeadForm(instance=lead)
    return render(request, 'leads/partials/lead_drawer.html', {'form': form, 'lead': lead})


@login_required
@require_permission('access_leads')
def lead_detail(request, pk, tab='', message_pk=None):
    """The lead's page: the details column on the left, and the Emails or Estimates tab.

    ``/leads/<pk>/`` opens the draft to review when there is one, else the list of
    emails; ``emails/`` is always the list, ``emails/<id>/`` one email, ``estimates/``.
    """
    lead = _lead_or_404(request.user, pk)
    user = request.user
    can_see_estimates = user.has_app_permission('access_invoices')
    if tab == 'estimates' and not can_see_estimates:
        return HttpResponseForbidden('You cannot see estimates.')
    estimates = []
    if can_see_estimates:
        from apps.invoices.models import visible_estimates

        estimates = visible_estimates(user).filter(lead=lead).order_by('-number')
    from apps.crm import outbox
    from apps.crm.models import Company, EmailTemplate, Mailbox

    emails = list(
        ClientMessage.objects.filter(lead=lead).exclude(state=ClientMessage.DRAFT)
        .select_related('author', 'estimate', 'mailbox').order_by('-created_at', '-pk')
    )
    if not can_see_estimates:
        emails = [message for message in emails if message.estimate_id is None]
    draft = lead.open_draft
    if draft is not None:
        emails.insert(0, draft)
    opened = None
    if message_pk is not None:
        opened = next((message for message in emails if message.pk == message_pk), None)
        if opened is None:
            raise Http404('No such email.')
        if opened.is_received and opened.read_at is None:
            opened.read_at = timezone.now()
            ClientMessage.objects.filter(pk=opened.pk).update(read_at=opened.read_at)
    elif not tab and draft is not None:
        opened = draft
    tab = tab or 'emails'
    thread = []
    if opened is not None and opened.gmail_thread_id:
        thread = [
            message for message in emails
            if message.gmail_thread_id == opened.gmail_thread_id and message.pk != opened.pk
        ]
    index = emails.index(opened) if opened is not None else None
    queue_ids = review_queue()
    position = queue_ids.index(lead.pk) if lead.pk in queue_ids else None
    company = Company.load()
    mailbox = (draft.mailbox if draft and draft.mailbox else None) or outbox.lead_mailbox(lead)
    # No mailbox of its own: any in the outreach pool sends it, so the counter is the pool's.
    counted = [mailbox] if mailbox else Mailbox.pool()
    return render(request, 'leads/lead_detail.html', {
        'tab': tab,
        'emails': emails,
        'opened': opened,
        'thread': thread,
        'opened_index': index + 1 if index is not None else None,
        'opened_prev': emails[index - 1] if index else None,
        'opened_next': emails[index + 1] if index is not None and index + 1 < len(emails) else None,
        'unread_count': sum(1 for message in emails if message.is_unread_reply),
        'email_counts': {
            'sent': sum(1 for message in emails if message.state in (ClientMessage.SENT, ClientMessage.QUEUED)),
            'replies': sum(1 for message in emails if message.is_received),
        },
        'draft': draft,
        'mailboxes': Mailbox.objects.all(),
        'email_templates': EmailTemplate.objects.filter(is_active=True),
        'sending_mailbox': mailbox,
        'sending_label': mailbox.email if mailbox else ('outreach mailboxes' if len(counted) > 1 else ', '.join(box.email for box in counted)),
        'sent_today': sum(outbox.sent_today(box, company) for box in counted),
        'send_limit': sum(box.limit(company) for box in counted),
        'company': company,
        'today': outbox.local_today(company),
        'paused_until': company.send_paused_until if outbox.is_paused(company) else None,
        'in_window': outbox.in_window(company),
        'next_window': outbox.next_window_start(company),
        'review_count': len(queue_ids),
        'review_position': position + 1 if position is not None else None,
        'review_prev': queue_ids[position - 1] if position else None,
        'review_next': queue_ids[position + 1] if position is not None and position + 1 < len(queue_ids) else (
            queue_ids[0] if position is None and queue_ids else None
        ),
        'can_reply': bool(lead.email) and not lead.do_not_contact and Mailbox.objects.exists() and any(
            message.state in (ClientMessage.SENT, ClientMessage.RECEIVED) and message.gmail_thread_id
            for message in emails
        ),
        'lead': lead,
        'statuses': LeadStatus.objects.all(),
        'estimates': estimates,
        'can_see_estimates': can_see_estimates,
        'can_estimate': can_see_estimates and user.has_app_permission('invoices_create') and not lead.is_converted,
        'can_convert': user.has_app_permission('clients_create') and not lead.is_converted,
        'notes': lead.lead_notes.select_related('author'),
        'note_form': LeadNoteForm(),
    })


@login_required
@require_permission('access_leads')
@require_POST
def lead_move(request, pk):
    """The board's drag and drop, and the status picker on the lead's page."""
    lead = _lead_or_404(request.user, pk)
    raw = request.POST.get('status', '')
    status = LeadStatus.objects.filter(pk=raw).first() if raw.isdigit() else None
    if status is None:
        return HttpResponse('Choose a status.', status=400)
    try:
        services.move(lead, status)
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    if request.POST.get('reload'):
        return _redirect(reverse('lead_detail', args=[lead.pk]))
    return HttpResponse(status=204)


@login_required
@require_permission('access_leads')
@require_POST
def lead_note_create(request, pk):
    lead = _lead_or_404(request.user, pk)
    form = LeadNoteForm(request.POST)
    if form.is_valid() and form.cleaned_data['body'].strip():
        LeadNote.objects.create(lead=lead, body=form.cleaned_data['body'].strip(), author=request.user)
        lead.save(update_fields=['updated_at'])
    return render(request, 'leads/partials/notes.html', {
        'lead': lead, 'notes': lead.lead_notes.select_related('author'), 'note_form': LeadNoteForm(),
    })


@login_required
@require_permission('access_leads')
@require_POST
def lead_note_delete(request, pk, note_pk):
    lead = _lead_or_404(request.user, pk)
    note = get_object_or_404(LeadNote, pk=note_pk, lead=lead)
    if note.author_id != request.user.pk and not request.user.is_admin:
        return HttpResponseForbidden('Only the author can delete this note.')
    note.delete()
    return render(request, 'leads/partials/notes.html', {
        'lead': lead, 'notes': lead.lead_notes.select_related('author'), 'note_form': LeadNoteForm(),
    })


@login_required
@require_permission('access_leads')
@require_POST
def lead_delete(request, pk):
    """Admins delete a lead with no estimates that never became a client (mistakes, spam)."""
    lead = _lead_or_404(request.user, pk)
    if not request.user.is_admin:
        return HttpResponseForbidden('Admin access required')
    if lead.is_converted:
        return HttpResponse('This lead is a client now. It stays for the history.', status=400)
    if lead.estimates.exists():
        return HttpResponse('This lead has estimates. Move it to Lost instead.', status=400)
    lead.delete()
    return _redirect(reverse('lead_list'))


@login_required
@require_permission('access_leads')
@require_permission('clients_create')
def lead_convert(request, pk):
    """Make the lead a client. From an accepted estimate (``?estimate=``) it then makes the invoice."""
    lead = _lead_or_404(request.user, pk)
    if lead.is_converted:
        return HttpResponse('This lead is already a client.', status=400)
    raw_estimate = request.POST.get('estimate') or request.GET.get('estimate') or ''
    estimates = lead.estimates.filter(client__isnull=True)
    from_estimate = estimates.filter(pk=raw_estimate).first() if raw_estimate.isdigit() else None
    project_estimate = (
        from_estimate
        or estimates.filter(accepted_at__isnull=False).order_by('-number').first()
        or estimates.order_by('-number').first()
    )
    can_invoice = (
        from_estimate is not None
        and from_estimate.accepted_at is not None
        and from_estimate.invoice_id is None
        and request.user.has_app_permission('access_invoices')
        and request.user.has_app_permission('invoices_create')
    )
    can_project = request.user.has_app_permission('access_projects') and request.user.has_app_permission(
        'projects_create',
    )
    form = ConvertForm(request.POST or None, user=request.user, lead=lead)
    if request.method == 'POST' and form.is_valid():
        existing = form.cleaned_data['client'] if form.cleaned_data['target'] == ConvertForm.EXISTING else None
        project_name = form.cleaned_data['project_name'] if (can_project and form.cleaned_data['create_project']) else ''
        try:
            client, project = services.convert(
                lead, user=request.user, client=existing, project_name=project_name,
                project_estimate=project_estimate,
            )
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
        else:
            if can_invoice:
                from apps.invoices.estimates import convert_to_invoice

                from_estimate.refresh_from_db()
                try:
                    invoice = convert_to_invoice(from_estimate)
                except ValidationError:
                    # The client is made; the estimate page says what is missing to invoice it.
                    return _redirect(reverse('estimate_detail', args=[from_estimate.pk]))
                return _redirect(reverse('invoice_detail', args=[invoice.pk]))
            return _redirect(reverse('client_detail', args=[client.pk]))
    return render(request, 'leads/partials/convert_drawer.html', {
        'lead': lead,
        'form': form,
        'from_estimate': from_estimate,
        'can_invoice': can_invoice,
        'can_project': can_project,
        'project_estimate': project_estimate,
    })


# --- Emails from a connected mailbox ------------------------------------------------


def review_queue():
    """Leads with a draft to review, oldest draft first (J/K)."""
    ids = ClientMessage.objects.filter(
        state=ClientMessage.DRAFT, lead__isnull=False, lead__client__isnull=True,
    ).order_by('pk').values_list('lead_id', flat=True)
    return list(dict.fromkeys(ids))


def _draft_or_404(lead, message_pk):
    return get_object_or_404(ClientMessage, pk=message_pk, lead=lead)


@login_required
@require_permission('access_leads')
@require_POST
def lead_email_new(request, pk):
    """"Write email": an empty draft to the lead (or the one already open)."""
    from apps.crm import outbox

    lead = _lead_or_404(request.user, pk)
    draft = lead.open_draft or outbox.create_draft(lead, subject='', body='', user=request.user)
    # The draft's own URL (no #fragment): a redirect that only changes the fragment
    # of the page you are on does not reload it.
    return _redirect(reverse('lead_email_open', args=[lead.pk, draft.pk]))


@login_required
@require_permission('access_leads')
@require_POST
def lead_email_save(request, pk, message_pk):
    """Autosave of the draft card."""
    from apps.crm import outbox
    from apps.crm.models import Mailbox

    lead = _lead_or_404(request.user, pk)
    message = _draft_or_404(lead, message_pk)
    raw_mailbox = request.POST.get('mailbox')
    if raw_mailbox is None:
        mailbox = outbox.UNCHANGED
    else:  # empty: any outreach mailbox
        mailbox = Mailbox.objects.filter(pk=raw_mailbox).first() if raw_mailbox.isdigit() else None
    try:
        outbox.update_draft(
            message, subject=request.POST.get('subject'), body=request.POST.get('body'),
            recipients=request.POST.get('recipients'), mailbox=mailbox,
        )
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    return HttpResponse(f'Saved {timezone.localtime():%H:%M}')


@login_required
@require_permission('access_leads')
@require_POST
def lead_email_template(request, pk, message_pk):
    """The Template dropdown on the draft: rewrite it from the chosen template (empty: keep the text)."""
    from apps.crm import outbox
    from apps.crm.models import EmailTemplate

    lead = _lead_or_404(request.user, pk)
    message = _draft_or_404(lead, message_pk)
    raw = request.POST.get('template', '')
    template = EmailTemplate.objects.filter(pk=raw, is_active=True).first() if raw.isdigit() else None
    if raw and template is None:
        return HttpResponse('That template is not active any more.', status=400)
    try:
        outbox.apply_template(message, template)
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    return _redirect(reverse('lead_email_open', args=[lead.pk, message.pk]))


def _send_after(data):
    """The "Send after" day of the form, None when empty; refused when it is not a date."""
    raw = (data.get('send_after') or '').strip()
    if not raw:
        return None
    day = parse_date(raw) if len(raw) == 10 else None
    if day is None:
        raise ValidationError('Send after must be a date.')
    return day


@login_required
@require_permission('access_leads')
@require_POST
def lead_email_action(request, pk, message_pk, action):
    """Queue, Queue first, Send now, Skip, Do not contact, take a queued email back to draft,
    or hold a queued email until a day (schedule; send_after empty clears it)."""
    from apps.crm import outbox

    lead = _lead_or_404(request.user, pk)
    message = _draft_or_404(lead, message_pk)
    try:
        if message.state == ClientMessage.DRAFT and ('subject' in request.POST or 'body' in request.POST):
            outbox.update_draft(message, subject=request.POST.get('subject'), body=request.POST.get('body'),
                                recipients=request.POST.get('recipients'))
        send_after = _send_after(request.POST)
        # Left out of the form (Move to front): a queued email keeps its day.
        held = {'send_after': send_after} if 'send_after' in request.POST else {}
        if action == 'queue':
            outbox.queue(message, user=request.user, **held)
            note = f'Queued, from {send_after:%a %-d %b}.' if send_after else 'Queued.'
        elif action == 'first':
            outbox.queue(message, user=request.user, first=True, **held)
            note = 'Queued first: it goes out before the rest of the queue.'
        elif action == 'schedule':
            if message.state != ClientMessage.QUEUED:
                return HttpResponse('Queue it first.', status=400)
            outbox.queue(message, user=request.user, send_after=send_after)
            note = f'It goes out from {send_after:%a %-d %b}.' if send_after else 'It goes out with the queue.'
        elif action == 'now':
            outbox.send_draft_now(message, user=request.user)
            note = f'Sent to {message.recipients}.'
        elif action == 'skip':
            outbox.skip(message)
            note = 'Skipped.'
        elif action == 'block':
            imports.mark_do_not_contact(lead, reason=request.POST.get('reason', '') or 'Do not contact', user=request.user)
            outbox.skip(message)
            note = f'{lead.name} will not be contacted.'
        elif action == 'unqueue':
            outbox.unqueue(message)
            note = 'Back to draft.'
        else:
            return HttpResponse('Unknown action.', status=400)
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    # Stay on the lead: the email shows read-only with its new state (J goes on to the next draft).
    response = _redirect(reverse('lead_email_open', args=[lead.pk, message.pk]))
    response['HX-Trigger'] = json.dumps({'infoToast': {'target': 'body', 'message': note}})
    return response


@login_required
@require_permission('access_leads')
@require_POST
def lead_reply(request, pk):
    """Reply at once in the lead's Gmail thread."""
    from apps.crm import outbox
    from apps.crm.gmail import GmailError

    lead = _lead_or_404(request.user, pk)
    body = request.POST.get('body', '').strip()
    if not body:
        return HttpResponse('Write the reply first.', status=400)
    try:
        outbox.reply(lead, user=request.user, body=body)
    except ValidationError as exc:
        return HttpResponse(exc.messages[0], status=400)
    except GmailError as exc:
        return HttpResponse(f'Not sent: {exc}', status=400)
    return _redirect(reverse('lead_detail', args=[lead.pk]))
