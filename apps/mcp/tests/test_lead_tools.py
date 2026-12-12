"""Lead tools on /mcp and the POST /api/leads/import endpoint."""
import pytest

from apps.accounts.factories import AdminUserFactory
from apps.leads.factories import LeadFactory, status
from apps.leads.models import BlockedContact, Lead, LeadLabel

from .conftest import McpClient, make_application, make_token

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


class TestImportEndpoint:
    def post(self, client, token, data):
        return client.post(
            '/api/leads/import', data=data, content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {token}',
        )

    def test_token_issued_for_mcp_works_here(self, client, admin):
        # Agents ask for tokens with resource=<host>/mcp (RFC 8707); the import API is the same service.
        token = make_token(admin, scope=LEADS, resource=['http://testserver/mcp'])
        assert self.post(client, token, {'name': 'Roof Ltd'}).status_code == 201

    def test_token_for_another_host_is_refused(self, client, admin):
        token = make_token(admin, scope=LEADS, resource=['https://elsewhere.example/mcp'])
        assert self.post(client, token, {'name': 'Roof Ltd'}).status_code == 401

    def test_creates_then_updates(self, client, admin):
        token = make_token(admin, scope=LEADS, application=make_application(name='Social audit'))
        data = {'name': 'Roof Ltd', 'website': 'https://roof.co.uk/', 'email': 'info@roof.co.uk', 'labels': ['Tier 3']}
        first = self.post(client, token, data)
        assert first.status_code == 201, first.content
        body = first.json()
        assert body['created'] is True and body['status'] == 'New' and body['skipped'] is None
        second = self.post(client, token, data)
        assert second.status_code == 200 and second.json()['lead_id'] == body['lead_id']
        assert Lead.objects.count() == 1

    def test_needs_a_token_with_leads(self, client, admin):
        assert client.post('/api/leads/import', data={}, content_type='application/json').status_code == 401
        tasks_only = make_token(admin, scope='tasks:read')
        assert self.post(client, tasks_only, {'name': 'X'}).status_code == 403

    def test_bad_input(self, client, admin):
        token = make_token(admin, scope=LEADS)
        assert self.post(client, token, {'name': ''}).status_code == 400
        response = self.post(client, token, {'name': 'X', 'tier': 3})
        assert response.status_code == 400 and 'tier' in response.json()['error']
        assert self.post(client, token, ['x']).status_code == 400

    def test_get_is_not_allowed(self, client):
        assert client.get('/api/leads/import').status_code == 405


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
            'id': created['draft_id'], 'subject': 'New', 'body': 'Text', 'to': 'info@roof.co.uk',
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

    def test_import_endpoint_takes_template(self, client, admin, template):
        import json as _json

        token = make_token(admin, scope=LEADS)
        response = client.post(
            '/api/leads/import', _json.dumps({'name': 'Roof', 'email': 'b@roof.co.uk', 'template': 'inactive',
                                              'variables': {'finding': 'Y.'}}),
            content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {token}',
        )
        assert response.status_code == 201, response.content
        assert response.json()['draft_id']
