"""The lead page's email card: write, autosave, queue, skip, do not contact, reply; review order; import draft."""
import json

import pytest
from django.urls import reverse

from apps.accounts.factories import AdminUserFactory
from apps.clients.models import ClientMessage
from apps.crm import outbox
from apps.crm.models import Mailbox
from apps.leads import imports
from apps.leads.factories import LeadFactory, status

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    status()
    return AdminUserFactory()


@pytest.fixture
def mailbox():
    return Mailbox.objects.create(email='contact@webftl.com', refresh_token='r', is_default=True)


@pytest.fixture
def signed_in(client, admin):
    client.force_login(admin)
    return client


def _draft(lead, **kwargs):
    return outbox.create_draft(lead, subject=kwargs.get('subject', 'Hi'), body=kwargs.get('body', 'Hello'))


class TestLeadPage:
    def test_write_email_opens_one_draft(self, signed_in, mailbox):
        lead = LeadFactory(email='info@roof.co.uk')
        first = signed_in.post(reverse('lead_email_new', args=[lead.pk]))
        signed_in.post(reverse('lead_email_new', args=[lead.pk]))
        assert lead.messages.filter(state=ClientMessage.DRAFT).count() == 1
        draft = lead.messages.get(state=ClientMessage.DRAFT)
        # Its own URL, without a #fragment, so the browser loads it even from /leads/<pk>/.
        assert first['HX-Redirect'] == reverse('lead_email_open', args=[lead.pk, draft.pk])
        page = signed_in.get(reverse('lead_detail', args=[lead.pk]))
        assert page.status_code == 200 and b'lead-draft' in page.content

    def test_autosave(self, signed_in, mailbox):
        lead = LeadFactory()
        draft = _draft(lead)
        response = signed_in.post(reverse('lead_email_save', args=[lead.pk, draft.pk]), {'subject': 'New', 'body': 'Text'})
        assert response.status_code == 200
        draft.refresh_from_db()
        assert (draft.subject, draft.body) == ('New', 'Text')

    def test_queue_stays_on_the_lead_and_j_goes_on(self, signed_in, mailbox):
        first, second = LeadFactory(), LeadFactory()
        draft = _draft(first)
        _draft(second)
        response = signed_in.post(reverse('lead_email_action', args=[first.pk, draft.pk, 'queue']), {'subject': 'Edited'})
        assert response.status_code in (200, 204, 302)
        target = response.get('HX-Location') or response.get('HX-Redirect') or response.get('Location')
        assert target == reverse('lead_email_open', args=[first.pk, draft.pk])
        page = signed_in.get(target).content.decode()
        assert 'id="lead-email"' in page and 'Back to draft' in page and 'Send now' in page
        assert f'data-review-next="{reverse("lead_detail", args=[second.pk])}"' in page
        assert json.loads(response['HX-Trigger'])['infoToast']['message'].startswith('Queued')
        draft.refresh_from_db()
        assert draft.state == ClientMessage.QUEUED and draft.subject == 'Edited'

    def test_queue_first_and_move_to_front(self, signed_in, mailbox):
        lead = LeadFactory(email='info@roof.co.uk')
        draft = _draft(lead)
        page = signed_in.get(reverse('lead_email_open', args=[lead.pk, draft.pk])).content.decode()
        assert 'Queue first' in page
        response = signed_in.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'first']))
        assert json.loads(response['HX-Trigger'])['infoToast']['message'].startswith('Queued first')
        draft.refresh_from_db()
        assert draft.state == ClientMessage.QUEUED and draft.send_first
        other = _draft(LeadFactory(email='x@y.co.uk'))
        outbox.queue(other, user=None)
        page = signed_in.get(reverse('lead_email_open', args=[other.lead.pk, other.pk])).content.decode()
        assert 'Move to front' in page
        signed_in.post(reverse('lead_email_action', args=[other.lead.pk, other.pk, 'first']))
        other.refresh_from_db()
        assert other.send_first

    def test_send_now_sends_at_once_and_stays(self, signed_in, mailbox, monkeypatch):
        from apps.crm.tests.test_outbox import FakeGmail

        gmail = FakeGmail()
        monkeypatch.setattr(outbox, 'Gmail', lambda mailbox=None: gmail)
        lead = LeadFactory(email='info@roof.co.uk')
        draft = _draft(lead)
        page = signed_in.get(reverse('lead_email_open', args=[lead.pk, draft.pk])).content.decode()
        assert 'Send now' in page and 'Send first' not in page
        response = signed_in.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'now']), {'subject': 'Today'})
        assert response['HX-Redirect'] == reverse('lead_email_open', args=[lead.pk, draft.pk])
        assert json.loads(response['HX-Trigger'])['infoToast']['message'] == 'Sent to info@roof.co.uk.'
        draft.refresh_from_db()
        assert draft.state == ClientMessage.SENT and draft.subject == 'Today' and len(gmail.sent) == 1

    def test_do_not_contact_skips_and_flags(self, signed_in, mailbox):
        lead = LeadFactory(email='info@roof.co.uk')
        draft = _draft(lead)
        signed_in.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'block']))
        lead.refresh_from_db()
        draft.refresh_from_db()
        assert lead.do_not_contact and draft.state == ClientMessage.SKIPPED
        assert imports.blocked_entry('info@roof.co.uk', 'roof.co.uk') is not None

    def test_queue_refused_shows_why(self, signed_in):
        lead = LeadFactory()
        draft = _draft(lead)
        response = signed_in.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'queue']))
        assert response.status_code == 400 and b'mailbox' in response.content

    def test_unread_filter_and_badge(self, signed_in, mailbox):
        lead = LeadFactory()
        ClientMessage.objects.create(
            lead=lead, kind=ClientMessage.EMAIL, state=ClientMessage.RECEIVED, subject='Re: Hi', body='Yes',
            sender='bob@roof.co.uk', mailbox=mailbox,
        )
        listing = signed_in.get(reverse('lead_list'), {'email': 'unread'})
        assert lead.name.encode() in listing.content
        page = signed_in.get(reverse('lead_detail', args=[lead.pk]))
        assert b'1 new' in page.content
        # Seeing the list does not read it: opening the email does.
        assert ClientMessage.objects.filter(state=ClientMessage.RECEIVED, read_at__isnull=True).exists()
        reply = ClientMessage.objects.get(state=ClientMessage.RECEIVED)
        opened = signed_in.get(reverse('lead_email_open', args=[lead.pk, reply.pk]))
        assert opened.status_code == 200 and b'bob@roof.co.uk' in opened.content
        assert not ClientMessage.objects.filter(state=ClientMessage.RECEIVED, read_at__isnull=True).exists()

    def test_bounces_are_not_unread_replies(self, signed_in, mailbox):
        lead = LeadFactory()
        ClientMessage.objects.create(
            lead=lead, kind=ClientMessage.EMAIL, state=ClientMessage.RECEIVED, subject='Undelivered Mail',
            body='Quota exceeded', sender='mailer-daemon@host.io', mailbox=mailbox, is_bounce=True,
        )
        listing = signed_in.get(reverse('lead_list'), {'email': 'unread'})
        assert lead.name.encode() not in listing.content
        assert listing.context['lead_replies_unread']() == 0
        assert b'1 new' not in signed_in.get(reverse('lead_detail', args=[lead.pk])).content

    def test_settings_pages_render(self, signed_in, mailbox):
        assert signed_in.get(reverse('settings_mailboxes')).status_code == 200


class TestImportDraft:
    def test_import_adds_a_draft_once(self, admin, mailbox):
        data = {'name': 'Roof Ltd', 'email': 'info@roof.co.uk', 'draft': {'subject': 'Your Facebook', 'body': 'Hello'}}
        result = imports.import_lead(admin, data)
        draft = ClientMessage.objects.get(pk=result['draft_id'])
        assert draft.state == ClientMessage.DRAFT and draft.subject == 'Your Facebook'
        again = imports.import_lead(admin, data)
        assert again['draft_id'] is None
        assert ClientMessage.objects.filter(lead_id=result['lead_id']).count() == 1

    def test_no_draft_without_email(self, admin):
        result = imports.import_lead(admin, {'name': 'X', 'website': 'x.com', 'draft': {'subject': 'a', 'body': 'b'}})
        assert result['draft_id'] is None

    @pytest.mark.parametrize('draft', ['text', {'subject': 'a'}, {'subject': 'a', 'body': 'b', 'to': 'c'}])
    def test_bad_draft_is_refused(self, admin, draft):
        from django.core.exceptions import ValidationError

        with pytest.raises(ValidationError):
            imports.import_lead(admin, {'name': 'X', 'email': 'a@x.com', 'draft': draft})


class TestLeadPageLayout:
    def test_draft_opens_first_and_the_list_stays_reachable(self, signed_in, mailbox):
        lead = LeadFactory(email='info@roof.co.uk')
        sent = ClientMessage.objects.create(
            lead=lead, kind=ClientMessage.EMAIL, state=ClientMessage.SENT, subject='First', body='Hello there',
            recipients='info@roof.co.uk', mailbox=mailbox, gmail_thread_id='t1',
        )
        draft = ClientMessage.objects.create(
            lead=lead, kind=ClientMessage.EMAIL, state=ClientMessage.DRAFT, subject='Second', body='Follow up',
            recipients='info@roof.co.uk',
        )
        page = signed_in.get(reverse('lead_detail', args=[lead.pk])).content.decode()
        assert 'id="lead-draft"' in page and 'id="lead-emails"' not in page
        listing = signed_in.get(reverse('lead_emails', args=[lead.pk])).content.decode()
        assert 'id="lead-emails"' in listing and reverse('lead_email_open', args=[lead.pk, sent.pk]) in listing
        assert reverse('lead_email_open', args=[lead.pk, draft.pk]) in listing
        opened = signed_in.get(reverse('lead_email_open', args=[lead.pk, sent.pk])).content.decode()
        assert 'id="lead-email"' in opened and 'Hello there' in opened

    def test_another_leads_email_is_not_found(self, signed_in, mailbox):
        lead, other = LeadFactory(), LeadFactory()
        theirs = ClientMessage.objects.create(lead=other, kind=ClientMessage.EMAIL, state=ClientMessage.SENT, body='x')
        assert signed_in.get(reverse('lead_email_open', args=[lead.pk, theirs.pk])).status_code == 404

    def test_new_lead_drawer_has_no_lost_or_do_not_contact(self, signed_in):
        html = signed_in.get(reverse('lead_create')).content.decode()
        assert 'name="lost_reason"' not in html and 'name="do_not_contact"' not in html
        assert 'Add labels' in html
