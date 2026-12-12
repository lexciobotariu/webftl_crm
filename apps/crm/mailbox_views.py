"""Settings > Mailboxes (connect Google) and Settings > Sending. Admins only."""
import secrets

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_admin

from . import gmail, outbox
from .forms import SendingForm
from .models import Company, Mailbox
from .views import _render, _saved

STATE_KEY = 'gmail_oauth_state'


def _callback_url(request):
    return request.build_absolute_uri(reverse('mailbox_callback'))


def _mailboxes_page(request, error='', status=200):
    return _render(request, 'mailboxes.html', 'settings_mailboxes', {
        'mailboxes': Mailbox.objects.annotate(
            queued=Count('messages', filter=Q(messages__state='queued')),
        ),
        'configured': gmail.configured(),
        'callback_url': _callback_url(request),
        'mailbox_error': error,
    }, status=status)


@login_required
@require_admin
def settings_mailboxes(request):
    return _mailboxes_page(request)


@login_required
@require_admin
@require_POST
def mailbox_connect(request):
    if not gmail.configured():
        return _mailboxes_page(request, error='Set GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET in Dokploy first.', status=400)
    state = secrets.token_urlsafe(24)
    request.session[STATE_KEY] = state
    return redirect(gmail.authorize_url(_callback_url(request), state, request.POST.get('email', '')))


@login_required
@require_admin
def mailbox_callback(request):
    """Google sends the browser back here after Allow (or Cancel)."""
    expected = request.session.pop(STATE_KEY, None)
    if not expected or request.GET.get('state') != expected:
        return _mailboxes_page(request, error='That connection attempt expired. Press Connect Google again.', status=400)
    if request.GET.get('error'):
        return _mailboxes_page(request, error='Google did not connect the mailbox (cancelled or refused).', status=400)
    try:
        tokens = gmail.exchange_code(request.GET.get('code', ''), _callback_url(request))
        if not tokens.get('refresh_token'):
            raise gmail.GmailError('Google sent no refresh token. Remove the CRM app from the Google account and try again.')
        client = gmail.Gmail(access_token=tokens['access_token'])
        profile = client.profile()
        label_id = client.ensure_label()
    except gmail.GmailError as error:
        return _mailboxes_page(request, error=str(error), status=400)
    with transaction.atomic():
        mailbox = Mailbox.objects.filter(email__iexact=profile['emailAddress']).first() or Mailbox(
            email=profile['emailAddress'].lower(), is_default=not Mailbox.objects.exists(),
        )
        mailbox.refresh_token = tokens['refresh_token']
        mailbox.label_id = label_id
        mailbox.history_id = str(profile.get('historyId', ''))
        mailbox.connected_by = request.user
        mailbox.last_error = ''
        mailbox.save()
    _saved(request, f'{mailbox.email} connected.')
    return redirect('settings_mailboxes')


@login_required
@require_admin
@require_POST
def mailbox_edit(request, pk):
    mailbox = get_object_or_404(Mailbox, pk=pk)
    mailbox.display_name = request.POST.get('display_name', '').strip()[:100]
    fields = ['display_name']
    if request.POST.get('is_default'):
        Mailbox.objects.exclude(pk=pk).update(is_default=False)
        mailbox.is_default = True
        fields.append('is_default')
    mailbox.save(update_fields=fields)
    _saved(request, f'{mailbox.email} saved.')
    return redirect('settings_mailboxes')


@login_required
@require_admin
@require_POST
def mailbox_disconnect(request, pk):
    """Forget the token. Sent emails stay in the log; queued ones go back to draft."""
    mailbox = get_object_or_404(Mailbox, pk=pk)
    from apps.clients.models import ClientMessage

    ClientMessage.objects.filter(mailbox=mailbox, state=ClientMessage.QUEUED).update(
        state=ClientMessage.DRAFT, send_first=False,
    )
    gmail.revoke(mailbox.refresh_token)
    email, was_default = mailbox.email, mailbox.is_default
    mailbox.delete()
    if was_default:
        Mailbox.objects.filter(pk=getattr(Mailbox.objects.order_by('pk').first(), 'pk', None)).update(is_default=True)
    _saved(request, f'{email} disconnected.')
    return redirect('settings_mailboxes')


@login_required
@require_admin
def settings_sending(request):
    company = Company.load()
    form = SendingForm(request.POST or None, instance=company)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            _saved(request, 'Sending saved.')
            return redirect('settings_sending')
        status = 400
    else:
        status = 200
    return _render(request, 'sending.html', 'settings_sending', {
        'form': form,
        'next_window': outbox.next_window_start(company),
        'in_window': outbox.in_window(company),
    }, status=status)
