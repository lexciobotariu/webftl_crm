"""Lead emails through Gmail: drafts, the queue and its window, replies, bounces. Gmail is faked."""
import base64
import datetime
from email import message_from_bytes, policy
from zoneinfo import ZoneInfo

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.urls import reverse

from apps.accounts.factories import AdminUserFactory
from apps.clients.models import ClientMessage
from apps.crm import outbox
from apps.crm.gmail import GmailError
from apps.crm.models import Company, Mailbox
from apps.leads import imports
from apps.leads.factories import LeadFactory, status
from apps.leads.models import BlockedContact, Lead, LeadStatus

pytestmark = pytest.mark.django_db
LONDON = ZoneInfo('Europe/London')
# A Tuesday, 10:00 in London: inside the default window (Mon-Fri 09:00-17:00).
TUESDAY_10 = datetime.datetime(2026, 12, 15, 10, 0, tzinfo=LONDON)


class FakeGmail:
    def __init__(self, mailbox=None, access_token=None):
        self.mailbox = mailbox
        self.sent = []
        self.labelled = []
        self.history_items = []
        self.messages = {}
        self.search_items = []
        self.fail = None

    def send(self, raw, thread_id=''):
        if self.fail:
            raise GmailError(self.fail)
        self.sent.append((message_from_bytes(raw, policy=policy.default), thread_id))
        return {'id': f'm{len(self.sent)}', 'threadId': thread_id or f't{len(self.sent)}'}

    def add_label(self, message_id, label_id):
        self.labelled.append((message_id, label_id))

    def profile(self):
        return {'emailAddress': self.mailbox.email if self.mailbox else 'x@y.z', 'historyId': '100'}

    def history(self, start):
        return self.history_items, '200'

    def search(self, query):
        return self.search_items

    def message(self, message_id):
        return self.messages[message_id]

    def headers(self, message_id):
        self.header_calls = getattr(self, 'header_calls', 0) + 1
        return {h['name']: h['value'] for h in self.messages[message_id]['payload']['headers']}


@pytest.fixture
def gmail(monkeypatch):
    fake = FakeGmail()
    monkeypatch.setattr(outbox, 'Gmail', lambda mailbox=None: fake)
    return fake


@pytest.fixture
def admin():
    status()
    return AdminUserFactory()


@pytest.fixture
def mailbox():
    return Mailbox.objects.create(
        email='contact@webftl.com', display_name='Lex · Web FTL', refresh_token='r', label_id='L1',
        history_id='50', outreach=True,
    )


@pytest.fixture
def lead(admin):
    return LeadFactory(name='Roof Ltd', email='info@roof.co.uk')


def statuses_with_triggers():
    LeadStatus.objects.filter(name='Contacted').update(trigger=LeadStatus.SENT)
    LeadStatus.objects.filter(name='Proposal sent').update(trigger=LeadStatus.REPLIED)


class TestDrafts:
    def test_one_open_draft_per_lead(self, lead, mailbox):
        draft = outbox.create_draft(lead, subject='Hi', body='Hello')
        # No email yet: no mailbox of its own, any outreach mailbox sends it.
        assert draft.state == ClientMessage.DRAFT and draft.mailbox is None and draft.recipients == lead.email
        with pytest.raises(ValidationError):
            outbox.create_draft(lead, subject='Again', body='x')

    def test_queue_refuses_blocked_and_do_not_contact(self, lead, mailbox, admin):
        draft = outbox.create_draft(lead, subject='Hi', body='Hello')
        BlockedContact.objects.create(value='roof.co.uk')
        with pytest.raises(ValidationError, match='Do not contact list'):
            outbox.queue(draft, user=admin)
        BlockedContact.objects.all().delete()
        lead.do_not_contact = True
        lead.save()
        with pytest.raises(ValidationError, match='Do not contact'):
            outbox.queue(draft, user=admin)

    def test_queue_needs_a_mailbox(self, lead, admin):
        draft = outbox.create_draft(lead, subject='Hi', body='Hello')
        with pytest.raises(ValidationError, match='Connect a mailbox'):
            outbox.queue(draft, user=admin)

    def test_unqueue_and_skip(self, lead, mailbox, admin):
        draft = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        assert outbox.unqueue(draft).state == ClientMessage.DRAFT
        assert outbox.skip(draft).state == ClientMessage.SKIPPED


class TestWindow:
    def test_in_window(self):
        company = Company.load()
        assert outbox.in_window(company, TUESDAY_10)
        assert not outbox.in_window(company, TUESDAY_10.replace(hour=8))
        assert not outbox.in_window(company, datetime.datetime(2026, 12, 19, 10, tzinfo=LONDON))  # Saturday

    def test_next_window_start_skips_the_weekend(self):
        company = Company.load()
        friday_evening = datetime.datetime(2026, 12, 18, 18, tzinfo=LONDON)
        assert outbox.next_window_start(company, friday_evening) == datetime.datetime(2026, 12, 21, 9, tzinfo=LONDON)


class TestSendQueue:
    def test_sends_one_per_mailbox_first_ones_first_and_moves_the_lead(self, gmail, lead, mailbox, admin):
        statuses_with_triggers()
        other = LeadFactory(email='hello@other.co.uk')
        later = outbox.queue(outbox.create_draft(other, subject='Hi', body='Hello'), user=admin)
        first = outbox.queue(outbox.create_draft(lead, subject='Your Facebook', body='Hello'), user=admin, first=True)

        assert outbox.send_queue(TUESDAY_10) == 1
        first.refresh_from_db()
        later.refresh_from_db()
        assert first.state == ClientMessage.SENT and later.state == ClientMessage.QUEUED
        mime, thread = gmail.sent[0]
        assert mime['From'] == 'Lex · Web FTL <contact@webftl.com>' and mime['To'] == 'info@roof.co.uk'
        assert mime['List-Unsubscribe'] == '<mailto:contact@webftl.com?subject=unsubscribe>'
        assert thread == '' and first.gmail_thread_id == 't1'
        assert gmail.labelled == [('m1', 'L1')]
        lead.refresh_from_db()
        assert lead.status.name == 'Contacted'

        # The gap: nothing more from this mailbox until next_send_at.
        assert outbox.send_queue(TUESDAY_10) == 0
        mailbox.refresh_from_db()
        assert mailbox.next_send_at > TUESDAY_10
        assert outbox.send_queue(mailbox.next_send_at) == 1

    def test_nothing_outside_the_window_or_past_the_daily_limit(self, gmail, lead, mailbox, admin):
        outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        assert outbox.send_queue(TUESDAY_10.replace(hour=20)) == 0
        Company.objects.update(daily_send_limit=0)
        assert outbox.send_queue(TUESDAY_10) == 0
        assert gmail.sent == []

    def test_blocked_after_queueing_is_skipped(self, gmail, lead, mailbox, admin):
        message = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        imports.block('info@roof.co.uk')
        assert outbox.send_queue(TUESDAY_10) == 0
        message.refresh_from_db()
        assert message.state == ClientMessage.SKIPPED and gmail.sent == []

    def test_gmail_error_marks_failed(self, gmail, lead, mailbox, admin):
        gmail.fail = 'Gmail answered 403: nope'
        message = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        outbox.send_queue(TUESDAY_10)
        message.refresh_from_db()
        assert message.state == ClientMessage.FAILED and message.failed and 'nope' in message.error

    def test_lead_moves_forward_only(self, gmail, lead, mailbox, admin):
        statuses_with_triggers()
        lead.status = status('Proposal sent')
        lead.save()
        outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        outbox.send_queue(TUESDAY_10)
        lead.refresh_from_db()
        assert lead.status.name == 'Proposal sent'


def _gmail_message(message_id, thread_id, sender, body, subject='Re: Your Facebook', headers=(), labels=()):
    data = base64.urlsafe_b64encode(body.encode()).decode()
    return {
        'id': message_id, 'threadId': thread_id, 'labelIds': list(labels), 'internalDate': '1765965600000',
        'payload': {
            'mimeType': 'text/plain', 'body': {'data': data},
            'headers': [{'name': 'From', 'value': sender}, {'name': 'Subject', 'value': subject},
                        {'name': 'To', 'value': 'contact@webftl.com'},
                        {'name': 'Message-ID', 'value': f'<{message_id}@mail>'}, *headers],
        },
    }


class TestSync:
    @pytest.fixture
    def sent(self, gmail, lead, mailbox, admin):
        statuses_with_triggers()
        message = outbox.queue(outbox.create_draft(lead, subject='Your Facebook', body='Hello'), user=admin)
        outbox.send_queue(TUESDAY_10)
        message.refresh_from_db()
        return message

    def test_reply_is_stored_and_moves_the_lead(self, gmail, sent, lead, mailbox):
        gmail.history_items = [{'id': 'r1', 'threadId': 't1'}, {'id': 'x1', 'threadId': 'other'}]
        gmail.messages['r1'] = _gmail_message('r1', 't1', 'Bob <info@roof.co.uk>', 'Yes please.\n\nOn Tue Lex wrote:\n> Hello')
        gmail.messages['x1'] = _gmail_message('x1', 'other', 'news@shop.com', 'Not about a lead')
        assert outbox.sync_mailbox(mailbox) == 1
        reply = ClientMessage.objects.get(gmail_id='r1')
        assert reply.state == ClientMessage.RECEIVED and reply.body == 'Yes please.' and reply.lead == lead
        lead.refresh_from_db()
        assert lead.status.name == 'Proposal sent'
        mailbox.refresh_from_db()
        assert mailbox.history_id == '200'
        # Read again: nothing is stored twice.
        assert outbox.sync_mailbox(mailbox) == 0

    def test_out_of_office_does_not_move_the_lead(self, gmail, sent, lead, mailbox):
        gmail.history_items = [{'id': 'r1', 'threadId': 't1'}]
        gmail.messages['r1'] = _gmail_message(
            'r1', 't1', 'info@roof.co.uk', 'Away until Monday', subject='Automatic reply: Your Facebook',
            headers=[{'name': 'Auto-Submitted', 'value': 'auto-replied'}],
        )
        outbox.sync_mailbox(mailbox)
        assert ClientMessage.objects.get(gmail_id='r1').is_auto_reply
        lead.refresh_from_db()
        assert lead.status.name == 'Contacted'

    def test_bounce_fails_the_email_and_blocks_the_address(self, gmail, sent, lead, mailbox):
        gmail.history_items = [{'id': 'b1', 'threadId': 't1'}]
        gmail.messages['b1'] = _gmail_message('b1', 't1', 'Mail Delivery Subsystem <mailer-daemon@googlemail.com>',
                                              'Address not found', subject='Delivery Status Notification')
        outbox.sync_mailbox(mailbox)
        sent.refresh_from_db()
        assert sent.state == ClientMessage.FAILED
        assert imports.blocked_entry('info@roof.co.uk', 'roof.co.uk') is not None
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.status.kind == LeadStatus.LOST and lead.lost_reason == 'Email bounced'
        assert list(lead.labels.values_list('name', flat=True)) == ['Bounced']

    def test_bounce_from_a_security_gateway_by_its_subject(self, gmail, sent, lead, mailbox):
        gmail.history_items = [{'id': 'b2', 'threadId': 't1'}]
        gmail.messages['b2'] = _gmail_message('b2', 't1', 'Email Security <notify@gateway.example>',
                                              '550 5.7.1 rejected by the Spam filter', subject='** Message blocked **')
        outbox.sync_mailbox(mailbox)
        assert ClientMessage.objects.get(gmail_id='b2').is_bounce
        lead.refresh_from_db()
        assert lead.status.kind == LeadStatus.LOST and lead.do_not_contact

    def test_answer_from_gmail_itself_is_logged_as_sent(self, gmail, sent, lead, mailbox):
        gmail.history_items = [{'id': 'o1', 'threadId': 't1'}]
        gmail.messages['o1'] = _gmail_message('o1', 't1', 'contact@webftl.com', 'Following up', labels=['SENT'])
        outbox.sync_mailbox(mailbox)
        assert ClientMessage.objects.get(gmail_id='o1').state == ClientMessage.SENT

    def test_reply_goes_in_the_same_thread(self, gmail, sent, lead, admin):
        message = outbox.reply(lead, user=admin, body='Thanks!')
        mime, thread = gmail.sent[-1]
        assert thread == 't1' and mime['Subject'] == 'Re: Your Facebook'
        assert mime['In-Reply-To'] == sent.message_id_header
        assert message.state == ClientMessage.SENT

    def test_expired_history_starts_again(self, gmail, mailbox, monkeypatch):
        def gone(start):
            raise GmailError('gone', status=404)
        monkeypatch.setattr(gmail, 'history', gone)
        assert outbox.sync_mailbox(mailbox) == 0
        mailbox.refresh_from_db()
        assert mailbox.history_id == '100'

    def test_command_runs(self, gmail, mailbox):
        call_command('run_mailboxes')


class TestMailboxSettings:
    def test_pages_for_admins(self, client, admin, mailbox):
        client.force_login(admin)
        page = client.get(reverse('settings_mailboxes'))
        assert page.status_code == 200 and b'contact@webftl.com' in page.content
        assert client.get(reverse('settings_sending')).status_code == 200

    def test_connect_needs_google_settings(self, client, admin, settings):
        settings.GOOGLE_OAUTH_CLIENT_ID = ''
        client.force_login(admin)
        assert client.post(reverse('mailbox_connect')).status_code == 400

    def test_connect_and_callback(self, client, admin, settings, monkeypatch):
        settings.GOOGLE_OAUTH_CLIENT_ID = 'id'
        settings.GOOGLE_OAUTH_CLIENT_SECRET = 'secret'
        client.force_login(admin)
        response = client.post(reverse('mailbox_connect'))
        assert response.status_code == 302 and 'gmail.modify' in response['Location']
        state = client.session['gmail_oauth_state']

        from apps.crm import gmail as gmail_module

        monkeypatch.setattr(gmail_module, 'exchange_code', lambda code, uri: {'access_token': 'a', 'refresh_token': 'r'})

        class Profile(FakeGmail):
            def profile(self):
                return {'emailAddress': 'Contact@webftl.com', 'historyId': '9'}

            def ensure_label(self):
                return 'L9'

        monkeypatch.setattr(gmail_module, 'Gmail', Profile)
        assert client.get(reverse('mailbox_callback'), {'state': 'wrong', 'code': 'c'}).status_code == 400
        client.post(reverse('mailbox_connect'))
        state = client.session['gmail_oauth_state']
        response = client.get(reverse('mailbox_callback'), {'state': state, 'code': 'c'})
        assert response.status_code == 302
        mailbox = Mailbox.objects.get()
        assert mailbox.email == 'contact@webftl.com' and mailbox.outreach and mailbox.label_id == 'L9'
        assert mailbox.refresh_token == 'r'

    def test_disconnect_puts_queued_back_to_draft(self, client, admin, mailbox, lead, monkeypatch):
        from apps.crm import gmail as gmail_module

        monkeypatch.setattr(gmail_module, 'revoke', lambda token: None)
        lead.send_from = mailbox
        lead.save(update_fields=['send_from'])
        message = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        client.force_login(admin)
        client.post(reverse('mailbox_disconnect', args=[mailbox.pk]))
        message.refresh_from_db()
        assert message.state == ClientMessage.DRAFT and not Mailbox.objects.exists()

    def test_sending_settings_save(self, client, admin):
        client.force_login(admin)
        response = client.post(reverse('settings_sending'), {
            'days': ['0', '2'], 'send_start': '08:30', 'send_end': '12:00', 'send_timezone': 'Europe/Bucharest',
            'daily_send_limit': 15, 'send_gap_min': 2, 'send_gap_max': 5,
        })
        assert response.status_code == 302, response.content.decode()[:2000]
        company = Company.load()
        assert company.send_days == '0,2' and company.send_timezone == 'Europe/Bucharest'


class TestEmailFooter:
    def _body(self, lead, mailbox, body):
        message = outbox.create_draft(lead, subject='Hi', body=body)
        return outbox.build_mime(message, mailbox).get_content()

    def test_no_footer_by_default_even_with_a_company_address(self, lead, mailbox):
        company = Company.load()
        company.legal_name, company.address = 'Jane Doe', '1 Home Street, London'
        company.save()
        body = self._body(lead, mailbox, 'Hello')
        assert 'Jane Doe' not in body and 'Home Street' not in body

    def test_footer_from_sending_settings(self, lead, mailbox):
        company = Company.load()
        company.email_footer = '  WebFTL · contact@webftl.com\n'
        company.save()
        assert self._body(lead, mailbox, 'Hello').rstrip().endswith('Hello\n\n--\nWebFTL · contact@webftl.com')

    def test_footer_not_repeated_when_the_message_has_it(self, lead, mailbox):
        company = Company.load()
        company.email_footer = 'WebFTL · contact@webftl.com'
        company.save()
        assert self._body(lead, mailbox, 'Hello\n\nWebFTL · contact@webftl.com').count('contact@webftl.com') == 1

    def test_footer_saved_in_settings(self, client, admin):
        client.force_login(admin)
        response = client.post(reverse('settings_sending'), {
            'days': ['0'], 'send_start': '09:00', 'send_end': '17:00', 'send_timezone': 'Europe/London',
            'daily_send_limit': 20, 'send_gap_min': 1, 'send_gap_max': 3, 'email_footer': 'WebFTL',
        })
        assert response.status_code == 302
        assert Company.load().email_footer == 'WebFTL'


class TestUnsubscribe:
    def _mail(self, message_id, thread_id, sender, subject, body=''):
        return {
            'id': message_id, 'threadId': thread_id, 'internalDate': '1765800000000', 'labelIds': ['INBOX'],
            'payload': {
                'headers': [{'name': 'From', 'value': sender}, {'name': 'Subject', 'value': subject}],
                'mimeType': 'text/plain', 'body': {'data': base64.urlsafe_b64encode(body.encode()).decode()},
            },
        }

    def test_gmail_unsubscribe_mail_marks_the_lead(self, gmail, mailbox, lead):
        gmail.search_items = [{'id': 'u1', 'threadId': 'new-thread'}]
        gmail.messages['u1'] = self._mail('u1', 'new-thread', 'Bob <INFO@roof.co.uk>', 'unsubscribe')
        outbox.sync_mailbox(mailbox, gmail)
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.do_not_contact_reason == 'Unsubscribed'
        assert lead.status.kind == LeadStatus.LOST and lead.lost_reason == 'Unsubscribed'
        assert list(lead.labels.values_list('name', flat=True)) == ['Unsubscribed']
        assert BlockedContact.objects.filter(value='info@roof.co.uk').exists()
        assert ClientMessage.objects.filter(lead=lead, gmail_id='u1', state=ClientMessage.RECEIVED).exists()
        outbox.sync_mailbox(mailbox, gmail)  # seen once
        assert ClientMessage.objects.filter(gmail_id='u1').count() == 1

    def test_apple_mail_unsubscribe_is_not_an_auto_reply(self, gmail, mailbox, lead):
        mail = self._mail('u4', 'apple', 'info@roof.co.uk', 'unsubscribe',
                          'Apple Mail sent this email to unsubscribe from the message.')
        mail['payload']['headers'].append({'name': 'Auto-Submitted', 'value': 'auto-generated'})
        gmail.search_items = [{'id': 'u4', 'threadId': 'apple'}]
        gmail.messages['u4'] = mail
        outbox.sync_mailbox(mailbox, gmail)
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.status.kind == LeadStatus.LOST
        assert not ClientMessage.objects.get(gmail_id='u4').is_auto_reply

    def test_unknown_sender_or_other_subject_is_ignored(self, gmail, mailbox, lead):
        gmail.search_items = [{'id': 'u2', 'threadId': 'x'}, {'id': 'u3', 'threadId': 'y'}]
        gmail.messages['u2'] = self._mail('u2', 'x', 'someone@else.com', 'unsubscribe')
        gmail.messages['u3'] = self._mail('u3', 'y', 'info@roof.co.uk', 'Re: unsubscribe from what?')
        outbox.sync_mailbox(mailbox, gmail)
        lead.refresh_from_db()
        assert not lead.do_not_contact and not ClientMessage.objects.filter(gmail_id__in=['u2', 'u3']).exists()


class TestQueueFirst:
    def test_a_queued_email_moves_to_the_front(self, gmail, lead, mailbox, admin):
        earlier = outbox.queue(outbox.create_draft(LeadFactory(email='a@b.co.uk'), subject='a', body='b'), user=admin)
        waiting = outbox.queue(outbox.create_draft(lead, subject='Re: hi', body='Sure'), user=admin)
        outbox.queue(waiting, user=admin, first=True)
        assert outbox.send_queue(TUESDAY_10) == 1
        waiting.refresh_from_db()
        earlier.refresh_from_db()
        assert waiting.state == ClientMessage.SENT and earlier.state == ClientMessage.QUEUED


class TestSendNow:
    """Send now: at once, outside the window and the gap, counted in the daily limit."""

    def test_draft_goes_out_outside_the_window(self, gmail, mailbox, lead, admin, monkeypatch):
        statuses_with_triggers()
        monkeypatch.setattr(outbox, 'in_window', lambda company, now=None: False)
        draft = outbox.create_draft(lead, subject='Your Facebook', body='Hello')
        outbox.send_draft_now(draft, user=admin)
        draft.refresh_from_db()
        lead.refresh_from_db()
        assert draft.state == ClientMessage.SENT and draft.author == admin and draft.queued_at
        assert len(gmail.sent) == 1 and lead.status.name == 'Contacted'
        assert outbox.sent_today(mailbox, Company.load()) == 1

    def test_queued_email_and_over_the_daily_limit(self, gmail, mailbox, lead, admin):
        Company.objects.filter(pk=Company.load().pk).update(daily_send_limit=0)
        queued = outbox.queue(outbox.create_draft(lead, subject='a', body='b'), user=admin)
        outbox.send_draft_now(queued, user=admin)
        queued.refresh_from_db()
        assert queued.state == ClientMessage.SENT and len(gmail.sent) == 1

    def test_refused_for_do_not_contact_and_once_sent(self, gmail, mailbox, lead, admin):
        draft = outbox.create_draft(lead, subject='a', body='b')
        outbox.send_draft_now(draft, user=admin)
        with pytest.raises(ValidationError):
            outbox.send_draft_now(draft, user=admin)
        other = LeadFactory(email='x@y.co.uk')
        blocked = outbox.create_draft(other, subject='a', body='b')
        Lead.objects.filter(pk=other.pk).update(do_not_contact=True)
        with pytest.raises(ValidationError, match='Do not contact'):
            outbox.send_draft_now(blocked, user=admin)
        assert len(gmail.sent) == 1

    def test_gmail_failure_is_kept(self, gmail, mailbox, lead, admin):
        gmail.fail = 'Gmail answered 403: nope'
        draft = outbox.create_draft(lead, subject='a', body='b')
        with pytest.raises(ValidationError, match='403'):
            outbox.send_draft_now(draft, user=admin)
        draft.refresh_from_db()
        assert draft.state == ClientMessage.FAILED and '403' in draft.error


class TestAnyEmailWithTheLead:
    """Emails with a lead outside the CRM's threads: written in Gmail, or a new email from them."""

    @pytest.fixture
    def synced(self, mailbox):
        statuses_with_triggers()
        return mailbox

    def test_new_email_from_the_lead_is_stored_and_moves_it(self, gmail, synced, lead):
        gmail.history_items = [{'id': 'n1', 'threadId': 'fresh'}]
        gmail.messages['n1'] = _gmail_message('n1', 'fresh', 'Bob <info@roof.co.uk>', 'Can you call me?', subject='Website')
        outbox.sync_mailbox(synced)
        message = ClientMessage.objects.get(gmail_id='n1')
        assert message.lead == lead and message.state == ClientMessage.RECEIVED and message.read_at is None
        lead.refresh_from_db()
        assert lead.status.name == 'Proposal sent'  # the "they reply" status in these tests

    def test_reply_saying_unsubscribe_marks_the_lead(self, gmail, synced, lead):
        gmail.history_items = [{'id': 'n9', 'threadId': 'fresh'}]
        gmail.messages['n9'] = _gmail_message(
            'n9', 'fresh', 'Bob <info@roof.co.uk>', 'Unsubscribe\n\nOn Mon, Dec 15, 2026 Lex wrote:\n> Hi Bob',
            subject='Re: Website',
        )
        outbox.sync_mailbox(synced)
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.do_not_contact_reason == 'Unsubscribed'

    def test_email_written_in_gmail_to_the_lead(self, gmail, synced, lead):
        out = _gmail_message('o2', 'mine', 'contact@webftl.com', 'Hi Bob', subject='Quote', labels=['SENT'])
        out['payload']['headers'][2] = {'name': 'To', 'value': 'info@roof.co.uk'}
        gmail.history_items = [{'id': 'o2', 'threadId': 'mine', 'labelIds': ['SENT']}]
        gmail.messages['o2'] = out
        outbox.sync_mailbox(synced)
        assert ClientMessage.objects.get(gmail_id='o2').state == ClientMessage.SENT
        lead.refresh_from_db()
        assert lead.status.name == 'Contacted'

    def test_other_mail_colleagues_and_drafts_are_left_out(self, gmail, synced, lead):
        gmail.history_items = [
            {'id': 'x1', 'threadId': 'a'}, {'id': 'x2', 'threadId': 'b'},
            {'id': 'x3', 'threadId': 'c', 'labelIds': ['DRAFT']},
        ]
        gmail.messages['x1'] = _gmail_message('x1', 'a', 'news@shop.com', 'Sale')
        gmail.messages['x2'] = _gmail_message('x2', 'b', 'jane@roof.co.uk', 'Hello')  # same company, other address
        gmail.messages['x3'] = _gmail_message('x3', 'c', 'contact@webftl.com', 'draft to info@roof.co.uk')
        outbox.sync_mailbox(synced)
        assert not ClientMessage.objects.filter(gmail_id__in=['x1', 'x2', 'x3']).exists()
        assert gmail.header_calls == 2

    def test_backfill_brings_older_emails_once_as_read(self, gmail, mailbox, lead):
        gmail.search_items = [{'id': 'h2', 'threadId': 'old'}, {'id': 'h1', 'threadId': 'old'}]
        gmail.messages['h1'] = _gmail_message('h1', 'old', 'contact@webftl.com', 'Hi', subject='Old', labels=['SENT'])
        gmail.messages['h2'] = _gmail_message('h2', 'old', 'info@roof.co.uk', 'Thanks', subject='Re: Old')
        assert outbox.backfill(mailbox, gmail=gmail) == 2
        reply = ClientMessage.objects.get(gmail_id='h2')
        assert reply.lead == lead and reply.read_at is not None
        assert outbox.backfill(mailbox, gmail=gmail) == 0


class TestMailboxPool:
    @pytest.fixture
    def video(self):
        return Mailbox.objects.create(
            email='contact@videoftl.com', display_name='Lex · Video FTL', refresh_token='r', label_id='L2',
            outreach=True, signature='Lex\nVideo FTL',
        )

    def _queue(self, admin, count, body='Hello'):
        leads = [LeadFactory(name=f'Co {i}', email=f'info@co{i}.co.uk') for i in range(count)]
        for lead in leads:
            outbox.queue(outbox.create_draft(lead, subject='Hi', body=body), user=admin)
        return leads

    def test_outreach_mailboxes_share_the_queue_and_pin_the_lead(self, gmail, mailbox, video, admin):
        leads = self._queue(admin, 3)
        assert outbox.send_queue(TUESDAY_10) == 2  # one from each mailbox
        sent = ClientMessage.objects.filter(state=ClientMessage.SENT).order_by('pk')
        assert {message.mailbox.email for message in sent} == {'contact@webftl.com', 'contact@videoftl.com'}
        for message in sent:
            message.lead.refresh_from_db()
            assert message.lead.send_from == message.mailbox
        assert {str(m['From']) for m, _thread in gmail.sent} == {
            'Lex · Web FTL <contact@webftl.com>', 'Lex · Video FTL <contact@videoftl.com>',
        }
        assert ClientMessage.objects.filter(state=ClientMessage.QUEUED, lead=leads[2], mailbox=None).exists()

    def test_follow_up_goes_from_the_mailbox_of_the_first_email(self, gmail, mailbox, video, admin):
        lead = LeadFactory(email='info@roof.co.uk', send_from=video)
        first = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        assert first.mailbox == video
        mailbox.next_send_at = None
        assert outbox.send_queue(TUESDAY_10) == 1
        first.refresh_from_db()
        assert first.mailbox == video
        follow_up = outbox.create_draft(lead, subject='Re: Hi', body='Again')
        assert follow_up.mailbox == video

    def test_mailbox_off_outreach_sends_only_its_own_leads(self, gmail, mailbox, video, admin):
        video.outreach = False
        video.save()
        own = LeadFactory(email='info@own.co.uk', send_from=video)
        outbox.queue(outbox.create_draft(own, subject='Hi', body='x'), user=admin)
        self._queue(admin, 2)
        assert outbox.send_queue(TUESDAY_10) == 2
        assert ClientMessage.objects.get(lead=own).state == ClientMessage.SENT
        assert ClientMessage.objects.filter(state=ClientMessage.SENT, mailbox=video).count() == 1

    def test_own_daily_limit_and_gap(self, gmail, mailbox, video, admin):
        video.daily_limit, video.gap_min, video.gap_max = 1, 10, 10
        video.save()
        company = Company.load()
        assert video.limit(company) == 1 and video.gap(company) == (10, 10)
        assert mailbox.limit(company) == company.daily_send_limit
        self._queue(admin, 4)
        outbox.send_queue(TUESDAY_10)
        video.refresh_from_db()
        assert video.next_send_at == TUESDAY_10 + datetime.timedelta(minutes=10)
        later = TUESDAY_10 + datetime.timedelta(minutes=30)
        outbox.send_queue(later)
        assert ClientMessage.objects.filter(state=ClientMessage.SENT, mailbox=video).count() == 1
        assert ClientMessage.objects.filter(state=ClientMessage.SENT, mailbox=mailbox).count() == 2

    def test_signature_of_the_sending_mailbox(self, gmail, video, admin):
        lead = LeadFactory(email='info@roof.co.uk')
        message = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello\n\n{{signature}}'), user=admin)
        outbox.send_queue(TUESDAY_10)
        message.refresh_from_db()
        assert message.body == 'Hello\n\nLex\nVideo FTL'
        assert 'Lex\nVideo FTL' in gmail.sent[0][0].get_content()

    def test_send_now_picks_the_pool_mailbox_with_most_room(self, gmail, mailbox, video, admin):
        video.daily_limit = 5
        video.save()
        lead = LeadFactory(email='info@roof.co.uk')
        message = outbox.send_draft_now(outbox.create_draft(lead, subject='Hi', body='x'), user=admin)
        assert message.mailbox == mailbox  # 20 left against 5
        lead.refresh_from_db()
        assert lead.send_from == mailbox

    def test_mailbox_settings_save(self, client, admin, mailbox, video):
        client.force_login(admin)
        client.post(reverse('mailbox_edit', args=[video.pk]), {
            'display_name': 'Video', 'daily_limit': '25', 'gap_min': '3', 'gap_max': '', 'signature': ' Lex ',
        })
        video.refresh_from_db()
        assert (video.outreach, video.daily_limit, video.gap_min, video.gap_max, video.signature) == (
            False, 25, 3, None, 'Lex',
        )
        page = client.get(reverse('settings_mailboxes'))
        assert b'contact@videoftl.com' in page.content and b'own leads only' in page.content


def test_migration_pins_leads_with_emails_and_frees_new_drafts(admin, mailbox):
    import importlib

    from django.apps import apps

    migration = importlib.import_module('apps.crm.migrations.0009_mailbox_pool')
    talked = LeadFactory(email='a@a.co.uk')
    ClientMessage.objects.create(lead=talked, kind='email', state='sent', mailbox=mailbox, subject='Hi', body='x')
    old_draft = ClientMessage.objects.create(lead=talked, kind='email', state='draft', mailbox=mailbox, subject='Re', body='x')
    fresh = LeadFactory(email='b@b.co.uk')
    queued = ClientMessage.objects.create(lead=fresh, kind='email', state='queued', mailbox=mailbox, subject='Hi', body='x')
    migration.pin_and_release(apps, None)
    talked.refresh_from_db()
    fresh.refresh_from_db()
    old_draft.refresh_from_db()
    queued.refresh_from_db()
    assert talked.send_from == mailbox and old_draft.mailbox == mailbox
    assert fresh.send_from is None and queued.mailbox is None


@pytest.mark.parametrize('body, unsubscribe', [
    ('UNSUBSCRIBE', True), ('Unsubscribe.', True), ('unsubscribe\n\nSent from my iPhone', True),
    ('stop', False), ('How do I unsubscribe from your newsletter, and what does it cost?', False),
    ('unsubscribe\n' + 'x' * 200, False), ('', False),
])
def test_unsubscribe_reply(body, unsubscribe):
    assert outbox._is_unsubscribe_reply(body) is unsubscribe


def _weekday_ahead(days=7):
    """A Tuesday at least ``days`` from today, 10:00 in London (inside the default window)."""
    day = datetime.date.today() + datetime.timedelta(days=days)
    day += datetime.timedelta(days=(1 - day.weekday()) % 7)
    return datetime.datetime.combine(day, datetime.time(10), tzinfo=LONDON)


class TestHolding:
    """Pause until (Settings > Sending) and Send after on one email: holidays, follow-ups, out of office."""

    def test_send_after_holds_one_email_until_its_day(self, gmail, lead, mailbox, admin):
        later = _weekday_ahead()
        held = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin, send_after=later.date())
        other = outbox.queue(outbox.create_draft(LeadFactory(email='a@other.co.uk'), subject='Hi', body='x'), user=admin)
        assert outbox.send_queue(later - datetime.timedelta(days=1)) == 1
        held.refresh_from_db()
        other.refresh_from_db()
        assert held.state == ClientMessage.QUEUED and other.state == ClientMessage.SENT
        Mailbox.objects.update(next_send_at=None)
        assert outbox.send_queue(later) == 1
        held.refresh_from_db()
        assert held.state == ClientMessage.SENT

    def test_send_after_changes_and_clears_and_refuses_the_past(self, lead, mailbox, admin):
        day = _weekday_ahead().date()
        message = outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        assert outbox.queue(message, user=admin, send_after=day).send_after == day
        # Move to front keeps the day.
        assert outbox.queue(message, user=admin, first=True).send_after == day
        assert outbox.queue(message, user=admin, send_after=None).send_after is None
        with pytest.raises(ValidationError, match='today or a later day'):
            outbox.queue(message, user=admin, send_after=datetime.date(2020, 1, 1))
        outbox.queue(message, user=admin, send_after=day)
        assert outbox.unqueue(message).send_after is None

    def test_pause_until_holds_the_whole_queue(self, gmail, lead, mailbox, admin):
        resume = _weekday_ahead()
        company = Company.load()
        company.send_paused_until = resume.date()
        company.save()
        outbox.queue(outbox.create_draft(lead, subject='Hi', body='Hello'), user=admin)
        before = resume - datetime.timedelta(days=1)
        assert not outbox.in_window(company, before) and outbox.is_paused(company, before)
        assert outbox.send_queue(before) == 0
        assert outbox.next_window_start(company, before) == resume.replace(hour=9)
        assert outbox.send_queue(resume) == 1

    def test_lead_page_queue_with_a_day_and_reschedule(self, client, gmail, lead, mailbox, admin):
        client.force_login(admin)
        day = _weekday_ahead().date()
        draft = outbox.create_draft(lead, subject='Hi', body='Hello')
        url = reverse('lead_email_action', args=[lead.pk, draft.pk, 'queue'])
        assert client.post(url, {'send_after': day.isoformat()}).status_code in (200, 204)
        draft.refresh_from_db()
        assert draft.state == ClientMessage.QUEUED and draft.send_after == day
        client.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'first']))
        draft.refresh_from_db()
        assert draft.send_first and draft.send_after == day
        client.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'schedule']), {'send_after': ''})
        draft.refresh_from_db()
        assert draft.send_after is None
        bad = client.post(reverse('lead_email_action', args=[lead.pk, draft.pk, 'schedule']), {'send_after': 'soon'})
        assert bad.status_code == 400
        page = client.get(reverse('lead_email_open', args=[lead.pk, draft.pk]))
        assert b'Send after' in page.content

    def test_settings_sending_pause_until(self, client, admin):
        client.force_login(admin)
        day = _weekday_ahead().date()
        data = {'days': ['0', '1', '2', '3', '4'], 'send_start': '09:00', 'send_end': '17:00',
                'send_timezone': 'Europe/London', 'daily_send_limit': 20, 'send_gap_min': 1, 'send_gap_max': 3,
                'email_footer': '', 'send_paused_until': day.isoformat()}
        assert client.post(reverse('settings_sending'), data).status_code == 302
        assert Company.load().send_paused_until == day
        assert b'Paused until' in client.get(reverse('settings_sending')).content
