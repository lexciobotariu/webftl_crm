"""Leads from apps: one lead per company, About only at creation, skips, labels, do-not-contact."""
import pytest

from apps.accounts.factories import AdminUserFactory, UserFactory
from apps.clients.factories import ClientFactory
from apps.clients.models import ClientContact
from apps.leads import imports
from apps.leads.factories import LeadFactory, status
from apps.leads.models import BlockedContact, Lead, LeadLabel, LeadSource, LeadStatus

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    status()
    return AdminUserFactory()


ROOF = {
    'name': 'Roof Ltd', 'website': 'https://www.roof.co.uk/', 'email': 'info@roof.co.uk',
    'phone': '01482 123456', 'address': 'Hull HU1 1AA', 'source': 'Social audit',
    'labels': ['Tier 3'], 'about': 'Facebook low; Instagram missing.',
}


class TestDomains:
    @pytest.mark.parametrize('website, expected', [
        ('https://www.Roof.co.uk/contact', 'roof.co.uk'),
        ('roof.co.uk', 'roof.co.uk'),
        ('http://shop.roof.co.uk', 'shop.roof.co.uk'),
        ('', ''),
    ])
    def test_website_domain(self, website, expected):
        assert imports.website_domain(website) == expected

    def test_free_mail_is_not_a_company_domain(self):
        assert imports.company_domain('', 'bob@gmail.com') == ''
        assert imports.company_domain('', 'bob@roof.co.uk') == 'roof.co.uk'


class TestImport:
    def test_creates_the_lead(self, admin):
        result = imports.import_lead(admin, ROOF)
        lead = Lead.objects.get(pk=result['lead_id'])
        assert result == {'lead_id': lead.pk, 'created': True, 'status': 'New', 'skipped': None, 'draft_id': None}
        assert lead.description == ROOF['about']
        assert lead.source.name == 'Social audit'
        assert [label.name for label in lead.labels.all()] == ['Tier 3']
        assert lead.created_by == admin and lead.assignee == admin

    def test_starts_in_the_chosen_status(self, admin):
        LeadStatus.objects.filter(name='Contacted').update(trigger=LeadStatus.IMPORTED)
        assert imports.import_lead(admin, ROOF)['status'] == 'Contacted'

    def test_second_import_never_duplicates_and_keeps_about(self, admin):
        first = imports.import_lead(admin, ROOF)
        lead = Lead.objects.get(pk=first['lead_id'])
        lead.description = 'My own summary'
        lead.phone = ''
        lead.status = status('Proposal sent')
        lead.save()

        again = imports.import_lead(admin, {**ROOF, 'website': 'roof.co.uk', 'labels': ['Hot'], 'about': 'Facebook ok now.'})
        assert again['created'] is False and again['lead_id'] == lead.pk
        lead.refresh_from_db()
        assert Lead.objects.count() == 1
        assert lead.description == 'My own summary'
        assert lead.phone == ROOF['phone']  # empty field filled in
        assert lead.status.name == 'Proposal sent'  # never moved
        assert {label.name for label in lead.labels.all()} == {'Tier 3', 'Hot'}
        assert [note.body for note in lead.lead_notes.all()] == ['Facebook ok now.']

        imports.import_lead(admin, {**ROOF, 'about': 'Facebook ok now.'})
        assert lead.lead_notes.count() == 1  # the same text is not noted twice

    def test_same_about_adds_no_note(self, admin):
        imports.import_lead(admin, ROOF)
        imports.import_lead(admin, ROOF)
        assert Lead.objects.get().lead_notes.count() == 0

    def test_matches_by_email_domain_when_no_website(self, admin):
        lead = LeadFactory(email='sales@roof.co.uk', website='')
        assert imports.import_lead(admin, {'name': 'Roof', 'email': 'info@roof.co.uk'})['lead_id'] == lead.pk

    def test_free_mail_leads_are_not_merged(self, admin):
        LeadFactory(email='alice@gmail.com', website='')
        result = imports.import_lead(admin, {'name': 'Bob Plumbing', 'email': 'bob@gmail.com'})
        assert result['created'] is True

    def test_skips_existing_client(self, admin):
        ClientFactory(email='accounts@roof.co.uk')
        assert imports.import_lead(admin, ROOF) == {
            'lead_id': None, 'created': False, 'status': None, 'skipped': 'existing_client', 'draft_id': None,
        }
        assert not Lead.objects.exists()

    def test_skips_client_found_by_contact(self, admin):
        ClientContact.objects.create(client=ClientFactory(), name='Ann', email='ann@roof.co.uk')
        assert imports.import_lead(admin, ROOF)['skipped'] == 'existing_client'

    @pytest.mark.parametrize('value', ['roof.co.uk', 'info@roof.co.uk'])
    def test_skips_blocked_domain_or_address(self, admin, value):
        BlockedContact.objects.create(value=value)
        assert imports.import_lead(admin, ROOF)['skipped'] == 'blocked'
        assert not Lead.objects.exists()

    def test_skips_lead_marked_do_not_contact(self, admin):
        lead = LeadFactory(website='roof.co.uk', email='')
        lead.do_not_contact = True
        lead.save()
        result = imports.import_lead(admin, ROOF)
        assert result['skipped'] == 'do_not_contact' and result['lead_id'] == lead.pk

    def test_reuses_labels_and_sources_case_insensitive(self, admin):
        LeadLabel.objects.create(name='tier 3')
        LeadSource.objects.create(name='social audit')
        imports.import_lead(admin, ROOF)
        assert LeadLabel.objects.count() == 1 and LeadSource.objects.filter(name__iexact='social audit').count() == 1

    @pytest.mark.parametrize('data, message', [
        ({'name': ''}, 'name is required'),
        ({'name': 'X', 'email': 'nope'}, 'is not an email address'),
        ({'name': 'X', 'labels': 'Hot'}, 'labels must be a list'),
        ({'name': 'X', 'phone': 5}, 'phone must be text'),
    ])
    def test_bad_data(self, admin, data, message):
        with pytest.raises(imports.ValidationError, match=message):
            imports.import_lead(admin, data)

    def test_needs_the_leads_module(self):
        status()
        with pytest.raises(imports.PermissionDenied):
            imports.import_lead(UserFactory(), ROOF)


class TestDoNotContact:
    def test_marking_blocks_the_email(self, admin):
        lead = LeadFactory(email='Info@Roof.co.uk')
        imports.mark_do_not_contact(lead, reason='Asked to stop', user=admin)
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.do_not_contact_reason == 'Asked to stop' and lead.do_not_contact_at
        assert BlockedContact.objects.get().value == 'info@roof.co.uk'

    def test_ticking_it_in_the_drawer(self, client, admin):
        lead = LeadFactory(email='info@roof.co.uk')
        client.force_login(admin)
        response = client.post(f'/leads/{lead.pk}/edit/', {
            'name': lead.name, 'email': lead.email, 'status': lead.status_id,
            'do_not_contact': 'on', 'do_not_contact_reason': 'Unsubscribed',
        })
        assert response.status_code == 200, response.content
        lead.refresh_from_db()
        assert lead.do_not_contact and lead.do_not_contact_at
        assert BlockedContact.objects.filter(value='info@roof.co.uk', reason='Unsubscribed').exists()


class TestSettingsPages:
    def test_labels_page(self, client, admin):
        client.force_login(admin)
        assert client.post('/settings/lead-labels/add/', {'name': 'Hot', 'color': '#fb7185', 'position': 0}).status_code == 302
        assert client.post('/settings/lead-labels/add/', {'name': 'hot', 'color': '#fb7185', 'position': 1}).status_code == 400
        # Any colour, as hex, like project labels; old colour names are refused.
        assert client.post('/settings/lead-labels/add/', {'name': 'Cold', 'color': '#123abc', 'position': 2}).status_code == 302
        assert LeadLabel.objects.get(name='Cold').color == '#123abc'
        assert client.post('/settings/lead-labels/add/', {'name': 'Warm', 'color': 'red', 'position': 3}).status_code == 400
        page = client.get('/settings/lead-labels/')
        assert b'Hot' in page.content

    def test_blocked_page(self, client, admin):
        client.force_login(admin)
        assert client.post('/settings/do-not-contact/add/', {'value': 'https://www.Spam.com/x'}).status_code == 302
        assert BlockedContact.objects.get().value == 'spam.com'
        assert client.post('/settings/do-not-contact/add/', {'value': 'nonsense'}).status_code == 400
        assert b'spam.com' in client.get('/settings/do-not-contact/').content

    def test_one_status_receives_imports(self, client, admin):
        client.force_login(admin)
        new, contacted = status('New'), status('Contacted')
        LeadStatus.objects.filter(pk=new.pk).update(trigger=LeadStatus.IMPORTED)
        response = client.post(f'/settings/lead-statuses/{contacted.pk}/', {
            f's{contacted.pk}-name': 'Contacted', f's{contacted.pk}-kind': 'open', f's{contacted.pk}-color': '#a78bfa',
            f's{contacted.pk}-position': 1, f's{contacted.pk}-trigger': 'imported',
        })
        assert response.status_code == 400
        assert b'does that already' in response.content

    def test_board_shows_labels_and_filters(self, client, admin):
        hot = LeadLabel.objects.create(name='Hot', color='#fb7185')
        lead = LeadFactory(name='Labelled Co')
        lead.labels.add(hot)
        LeadFactory(name='Plain Co')
        client.force_login(admin)
        assert b'Hot' in client.get('/leads/').content
        page = client.get(f'/leads/?view=list&label={hot.pk}')
        assert b'Labelled Co' in page.content and b'Plain Co' not in page.content


def test_existing_agent_tokens_get_leads_scopes(admin):
    """Migration 0004: connections made before 0.50.0 keep access to everything."""
    import importlib

    from django.apps import apps as django_apps
    from oauth2_provider.models import get_access_token_model

    from apps.mcp.tests.conftest import make_token

    make_token(admin, scope='tasks:read time')
    migration = importlib.import_module('apps.leads.migrations.0004_existing_agents_get_leads')
    migration.add_leads_scopes(django_apps, None)
    assert get_access_token_model().objects.get().scope == 'tasks:read time leads:read leads:write'
