"""Lead tools on /mcp."""
import pytest

from apps.accounts.factories import AdminUserFactory
from apps.leads.factories import LeadFactory, status
from apps.leads.models import BlockedContact, Lead, LeadLabel

from .conftest import McpClient, make_token

pytestmark = pytest.mark.django_db

LEADS = 'leads:read leads:write'


@pytest.fixture
def admin():
    status()
    return AdminUserFactory()


@pytest.fixture
def leads_mcp(client, admin):
    return McpClient(client, make_token(admin, scope=LEADS))


def ok(result):
    assert result['isError'] is False, result['content'][0]['text']
    return result['structuredContent']


def refused(result):
    assert result['isError'] is True
    return result['content'][0]['text']


class TestLeadTools:
    def test_create_get_update_move_note(self, leads_mcp):
        created = ok(leads_mcp.call(
            'create_lead', name='Roof Ltd', website='roof.co.uk', labels=['Tier 3'], about='Low on Facebook.',
        ))
        assert created['created'] is True and created['url'].endswith(f'/leads/{created["lead_id"]}/')
        lead_id = created['lead_id']

        data = ok(leads_mcp.call('get_lead', lead=lead_id))
        assert data['about'] == 'Low on Facebook.' and data['labels'] == ['Tier 3']

        data = ok(leads_mcp.call('update_lead', lead=lead_id, phone='0148', labels=['Hot'], next_follow_up='2027-01-05'))
        assert data['phone'] == '0148' and data['labels'] == ['Hot'] and data['next_follow_up'] == '2027-01-05'
        assert 'about' in refused(leads_mcp.call('update_lead', lead=lead_id, about='x')).lower()

        assert ok(leads_mcp.call('move_lead', lead=lead_id, status='contacted'))['status'] == 'Contacted'
        assert 'Convert to client' in refused(leads_mcp.call('move_lead', lead=lead_id, status='Won'))

        ok(leads_mcp.call('add_lead_note', lead=lead_id, text='Called, call back Monday.'))
        assert ok(leads_mcp.call('get_lead', lead=lead_id))['notes'][0]['text'] == 'Called, call back Monday.'

    def test_list_leads(self, leads_mcp):
        hot = LeadLabel.objects.create(name='Hot')
        tagged = LeadFactory(name='Alpha')
        tagged.labels.add(hot)
        LeadFactory(name='Beta')
        LeadFactory(name='Gamma', status=status('Lost'))
        names = {row['name'] for row in ok(leads_mcp.call('list_leads'))['leads']}
        assert names == {'Alpha', 'Beta'}
        assert [row['name'] for row in ok(leads_mcp.call('list_leads', label='hot'))['leads']] == ['Alpha']
        assert len(ok(leads_mcp.call('list_leads', include_closed=True))['leads']) == 3

    def test_mark_do_not_contact(self, leads_mcp):
        lead = LeadFactory(email='a@roof.co.uk')
        assert ok(leads_mcp.call('mark_do_not_contact', lead=lead.pk, reason='Asked'))['do_not_contact'] is True
        assert BlockedContact.objects.filter(value='a@roof.co.uk').exists()

    def test_without_the_leads_module(self, client, member):
        status()
        mcp = McpClient(client, make_token(member, scope=LEADS))
        assert 'no access to Leads' in refused(mcp.call('list_leads'))

    def test_task_only_token_has_no_lead_tools(self, mcp):
        names = {tool['name'] for tool in mcp.rpc('tools/list')['result']['tools']}
        assert 'list_leads' not in names and 'search_tasks' in names


class TestDraftTools:
    def test_create_with_draft_then_rewrite_it(self, leads_mcp):
        created = ok(leads_mcp.call(
            'create_lead', name='Roof Ltd', email='info@roof.co.uk', draft_subject='Your Facebook', draft_body='Hello',
        ))
        assert created['draft_id']
        data = ok(leads_mcp.call('get_lead', lead=created['lead_id']))
        assert data['draft']['subject'] == 'Your Facebook'

        saved = ok(leads_mcp.call('save_lead_draft', lead=created['lead_id'], subject='New', body='Text'))
        assert saved['draft'] == {
            'id': created['draft_id'], 'subject': 'New', 'body': 'Text', 'to': 'info@roof.co.uk', 'from_mailbox': None,
            'template': None, 'variables': {},
        }

    def test_no_draft_for_do_not_contact(self, leads_mcp):
        lead = LeadFactory(email='a@b.co.uk', do_not_contact=True)
        assert 'do not contact' in refused(leads_mcp.call('save_lead_draft', lead=lead.pk, subject='a', body='b')).lower()


class TestTemplateTools:
    @pytest.fixture
    def template(self):
        from apps.crm.models import EmailTemplate

        return EmailTemplate.objects.create(
            name='Inactive', key='inactive', subject='About {{company}}',
            body='Hi{{#first_name}} {{first_name}}{{/first_name}},\n\n{{finding}}',
        )

    def test_list_and_create_from_template(self, leads_mcp, template):
        listed = ok(leads_mcp.call('list_email_templates'))
        assert listed['templates'][0]['key'] == 'inactive'
        assert listed['templates'][0]['variables'] == ['company', 'first_name', 'finding']
        created = ok(leads_mcp.call(
            'create_lead', name='Roof Ltd', email='info@roof.co.uk', contact_name='Bob Smith',
            template='inactive', variables={'finding': 'Facebook is quiet.'},
        ))
        draft = ok(leads_mcp.call('get_lead', lead=created['lead_id']))['draft']
        assert draft['subject'] == 'About Roof' and draft['body'] == 'Hi Bob,\n\nFacebook is quiet.'
        assert draft['template'] == 'inactive' and draft['variables'] == {'finding': 'Facebook is quiet.'}

    def test_missing_variable_makes_no_draft(self, leads_mcp, template):
        created = ok(leads_mcp.call('create_lead', name='Roof Ltd', email='info@roof.co.uk', template='inactive'))
        assert created['draft_id'] is None and created['missing_variables'] == ['finding']
        lead = Lead.objects.get(pk=created['lead_id'])
        assert 'Missing: finding' in lead.lead_notes.get().body

    def test_unknown_template_is_refused(self, leads_mcp, template):
        assert 'inactive' in refused(leads_mcp.call('create_lead', name='X', email='a@x.co.uk', template='nope'))

    def test_save_draft_from_template(self, leads_mcp, template):
        lead = LeadFactory(name='Roof Ltd', email='a@roof.co.uk', contact_name='')
        saved = ok(leads_mcp.call('save_lead_draft', lead=lead.pk, template='inactive', variables={'finding': 'X.'}))
        assert saved['draft']['body'] == 'Hi,\n\nX.'
        assert 'needs' in refused(leads_mcp.call('save_lead_draft', lead=lead.pk, template='inactive'))


class TestSendTool:
    @pytest.fixture
    def gmail(self, monkeypatch):
        from apps.crm import outbox
        from apps.crm.models import Mailbox
        from apps.crm.tests.test_outbox import FakeGmail

        Mailbox.objects.create(email='contact@webftl.com', refresh_token='r', outreach=True)
        fake = FakeGmail()
        monkeypatch.setattr(outbox, 'Gmail', lambda mailbox=None: fake)
        return fake

    def test_needs_the_send_scope(self, leads_mcp):
        names = {tool['name'] for tool in leads_mcp.rpc('tools/list')['result']['tools']}
        assert 'save_lead_draft' in names and 'send_lead_draft' not in names

    def test_queue_then_send_now(self, client, admin, gmail):
        mcp = McpClient(client, make_token(admin, scope=LEADS + ' leads:send'))
        lead = LeadFactory(email='info@roof.co.uk')
        ok(mcp.call('save_lead_draft', lead=lead.pk, subject='Hi', body='Hello'))
        queued = ok(mcp.call('send_lead_draft', lead=lead.pk, when='queue'))
        assert queued['state'] == 'queued' and not gmail.sent
        ok(mcp.call('send_lead_draft', lead=lead.pk, when='first'))
        assert lead.messages.get(state='queued').send_first
        sent = ok(mcp.call('send_lead_draft', lead=lead.pk, when='now'))
        assert sent['state'] == 'sent' and sent['to'] == 'info@roof.co.uk' and len(gmail.sent) == 1
        assert 'no draft' in refused(mcp.call('send_lead_draft', lead=lead.pk, when='now')).lower()

    def test_get_lead_shows_text_and_sender_of_our_emails(self, client, admin, gmail):
        mcp = McpClient(client, make_token(admin, scope=LEADS + ' leads:send'))
        lead = LeadFactory(email='info@roof.co.uk')
        ok(mcp.call('save_lead_draft', lead=lead.pk, subject='Hi', body='Hello there'))
        ok(mcp.call('send_lead_draft', lead=lead.pk, when='queue'))
        queued = ok(mcp.call('get_lead', lead=lead.pk))['emails'][0]
        assert queued['direction'] == 'out' and queued['state'] == 'queued'
        # Queued for any outreach mailbox: which one is known when it goes.
        assert queued['text'] == 'Hello there' and queued['from'] is None
        ok(mcp.call('send_lead_draft', lead=lead.pk, when='now'))
        sent = ok(mcp.call('get_lead', lead=lead.pk))['emails'][0]
        assert sent['state'] == 'sent' and sent['text'] == 'Hello there' and sent['from'] == 'contact@webftl.com'
        assert sent['mailbox'] == 'contact@webftl.com'

    def test_reply_draft_stays_on_the_mailbox_of_the_conversation(self, client, admin, gmail):
        from apps.crm.models import Mailbox

        video = Mailbox.objects.create(email='contact@videoftl.com', refresh_token='r', outreach=True)
        mcp = McpClient(client, make_token(admin, scope=LEADS + ' leads:send'))
        lead = LeadFactory(email='info@roof.co.uk')
        ok(mcp.call('save_lead_draft', lead=lead.pk, subject='Hi', body='Hello', from_mailbox='contact@videoftl.com'))
        assert ok(mcp.call('get_lead', lead=lead.pk))['draft']['from_mailbox'] == 'contact@videoftl.com'
        ok(mcp.call('send_lead_draft', lead=lead.pk, when='now'))
        data = ok(mcp.call('get_lead', lead=lead.pk))
        assert data['mailbox'] == 'contact@videoftl.com' and data['emails'][0]['mailbox'] == 'contact@videoftl.com'
        ok(mcp.call('save_lead_draft', lead=lead.pk, subject='Re: Hi', body='Thanks'))
        assert ok(mcp.call('get_lead', lead=lead.pk))['draft']['from_mailbox'] == 'contact@videoftl.com'
        error = refused(mcp.call('save_lead_draft', lead=lead.pk, subject='Re: Hi', body='x',
                                 from_mailbox='contact@webftl.com'))
        assert 'contact@videoftl.com' in error
        assert 'No connected mailbox' in refused(mcp.call(
            'save_lead_draft', lead=LeadFactory(email='a@b.co.uk').pk, subject='Hi', body='x', from_mailbox='x@y.z'))
        assert video.leads.filter(pk=lead.pk).exists()


def test_existing_tokens_get_the_send_scope(admin):
    import importlib

    from django.apps import apps as django_apps
    from oauth2_provider.models import AccessToken

    migration = importlib.import_module('apps.leads.migrations.0007_existing_agents_may_send')
    make_token(admin, scope=LEADS)
    make_token(admin, scope='leads:read')
    migration.add_send_scope(django_apps, None)
    writer, reader = (token.scope.split() for token in AccessToken.objects.order_by('pk'))
    assert 'leads:send' in writer and 'leads:send' not in reader


def test_bounced_leads_are_backfilled(admin):
    import importlib

    from django.apps import apps as django_apps

    from apps.clients.models import ClientMessage
    from apps.leads.models import LeadStatus

    migration = importlib.import_module('apps.leads.migrations.0008_bounced_leads')
    bounced, fine = LeadFactory(email='a@gone.co.uk'), LeadFactory(email='b@ok.co.uk')
    ClientMessage.objects.create(lead=bounced, kind=ClientMessage.EMAIL, state=ClientMessage.RECEIVED,
                                 subject='Undelivered Mail', body='x', is_bounce=True)
    migration.bounced(django_apps, None)
    bounced.refresh_from_db()
    fine.refresh_from_db()
    assert bounced.do_not_contact and bounced.status.kind == LeadStatus.LOST
    assert [label.name for label in bounced.labels.all()] == ['Bounced']
    assert not fine.do_not_contact and fine.status.kind == LeadStatus.OPEN


def test_unsubscribed_leads_are_backfilled(admin):
    import importlib

    from django.apps import apps as django_apps

    from apps.leads.models import LeadStatus

    migration = importlib.import_module('apps.leads.migrations.0009_unsubscribed_leads')
    gone = LeadFactory(email='a@gone.co.uk', do_not_contact=True, do_not_contact_reason='Unsubscribed')
    other = LeadFactory(email='b@ok.co.uk', do_not_contact=True, do_not_contact_reason='Asked by phone')
    migration.unsubscribed(django_apps, None)
    gone.refresh_from_db()
    other.refresh_from_db()
    assert gone.status.kind == LeadStatus.LOST and [label.name for label in gone.labels.all()] == ['Unsubscribed']
    assert other.status.kind == LeadStatus.OPEN and not other.labels.exists()


def test_unsubscribe_taken_for_auto_reply_is_backfilled(admin):
    import importlib

    from django.apps import apps as django_apps

    from apps.clients.models import ClientMessage
    from apps.leads.models import LeadStatus

    migration = importlib.import_module('apps.leads.migrations.0010_unsubscribe_requests')
    lead = LeadFactory(email='info@eress.co.uk')
    ClientMessage.objects.create(lead=lead, kind=ClientMessage.EMAIL, state=ClientMessage.RECEIVED,
                                 subject='unsubscribe', body='Apple Mail sent this', is_auto_reply=True)
    migration.unsubscribe_requests(django_apps, None)
    lead.refresh_from_db()
    assert lead.do_not_contact and lead.status.kind == LeadStatus.LOST
    assert [label.name for label in lead.labels.all()] == ['Unsubscribed']
    assert not ClientMessage.objects.get(lead=lead).is_auto_reply


class TestHoldTools:
    @pytest.fixture
    def mcp(self, client, admin, monkeypatch):
        from apps.crm import outbox
        from apps.crm.models import Mailbox
        from apps.crm.tests.test_outbox import FakeGmail

        Mailbox.objects.create(email='contact@webftl.com', refresh_token='r', outreach=True)
        monkeypatch.setattr(outbox, 'Gmail', lambda mailbox=None: FakeGmail())
        return McpClient(client, make_token(admin, scope=LEADS + ' leads:send'))

    def test_send_after_unqueue_skip_and_queued_filter(self, mcp):
        import datetime

        day = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
        lead = LeadFactory(email='info@roof.co.uk')
        LeadFactory(email='other@x.co.uk')
        ok(mcp.call('save_lead_draft', lead=lead.pk, subject='Hi', body='Hello'))
        queued = ok(mcp.call('send_lead_draft', lead=lead.pk, when='queue', send_after=day))
        assert queued['state'] == 'queued' and queued['send_after'] == day and day in queued['result']
        rows = ok(mcp.call('list_leads', queued=True))['leads']
        assert [row['id'] for row in rows] == [lead.pk] and rows[0]['send_after'] == day
        assert ok(mcp.call('get_lead', lead=lead.pk))['emails'][0]['send_after'] == day
        # Already queued: queue + send_after changes the day; null clears it.
        assert ok(mcp.call('send_lead_draft', lead=lead.pk, when='queue', send_after=None))['send_after'] is None
        assert 'later day' in refused(mcp.call('send_lead_draft', lead=lead.pk, when='queue', send_after='2020-01-01'))
        assert ok(mcp.call('send_lead_draft', lead=lead.pk, when='unqueue'))['state'] == 'draft'
        assert ok(mcp.call('list_leads', queued=True))['leads'] == []
        assert ok(mcp.call('send_lead_draft', lead=lead.pk, when='skip'))['state'] == 'skipped'

    def test_pause_sending(self, mcp):
        import datetime

        from apps.crm.models import Company

        day = (datetime.date.today() + datetime.timedelta(days=10)).isoformat()
        paused = ok(mcp.call('pause_sending', until=day))
        assert paused['paused_until'] == day and Company.load().send_paused_until.isoformat() == day
        assert 'later day' in refused(mcp.call('pause_sending', until='2020-01-01'))
        assert ok(mcp.call('pause_sending', until=None))['paused_until'] is None
        assert Company.load().send_paused_until is None

    def test_pause_sending_is_for_admins(self):
        from apps.accounts.factories import UserFactory
        from apps.mcp.lead_tools import pause_sending
        from apps.mcp.tools import ToolError

        with pytest.raises(ToolError, match='Only an admin'):
            pause_sending(None, UserFactory(), None)
