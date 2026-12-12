"""Email templates: rendering, the settings pages, drafts that follow their template, the lead's dropdown."""
from types import SimpleNamespace

import pytest
from django.urls import reverse

from apps.accounts.factories import AdminUserFactory
from apps.clients.models import ClientMessage
from apps.crm import outbox, templating
from apps.crm.models import EmailTemplate, Mailbox
from apps.leads import imports
from apps.leads.factories import LeadFactory, status

BODY = (
    '{Hi|Hello|Hi there}{{#first_name}} {{first_name}}{{/first_name}},\n\n'
    'I had a look at {{company}}. {{finding}}\n\n'
    '{{#review_ps}}\nP.S. {{review_ps}}\n{{/review_ps}}\n\nLex'
)


def lead_like(**kwargs):
    return SimpleNamespace(**{'pk': 1, 'name': 'Roof Ltd', 'contact_name': 'Bob Smith', 'website': '', **kwargs})


class TestRender:
    template = SimpleNamespace(subject='{Quick one|A question} about {{company}}', body=BODY)

    def test_variables_blocks_and_spin(self):
        subject, body = templating.render_for_lead(self.template, lead_like(), {'finding': 'Quiet on Facebook.'})
        assert subject in ('Quick one about Roof', 'A question about Roof')
        assert body.split('\n')[0] in ('Hi Bob,', 'Hello Bob,', 'Hi there Bob,')
        assert 'P.S.' not in body and '\n\n\n' not in body and body.endswith('Lex')

    def test_block_kept_when_it_has_a_value(self):
        _subject, body = templating.render_for_lead(
            self.template, lead_like(), {'finding': 'X.', 'review_ps': 'Ask for reviews.'},
        )
        assert 'P.S. Ask for reviews.' in body

    def test_same_lead_same_words(self):
        values = {'finding': 'X.'}
        first = templating.render_for_lead(self.template, lead_like(pk=5), values)
        assert all(templating.render_for_lead(self.template, lead_like(pk=5), values) == first for _ in range(5))
        assert len({templating.render_for_lead(self.template, lead_like(pk=n), values)[1] for n in range(40)}) > 1

    def test_missing_outside_a_block(self):
        with pytest.raises(templating.MissingVariables) as error:
            templating.render_for_lead(self.template, lead_like(), {})
        assert error.value.names == ['finding']

    def test_no_contact_name(self):
        _subject, body = templating.render_for_lead(self.template, lead_like(contact_name=''), {'finding': 'X.'})
        assert body.split('\n')[0] in ('Hi,', 'Hello,', 'Hi there,')

    @pytest.mark.parametrize('name, expected', [
        ('Roof Ltd', 'Roof'), ('Roof Limited', 'Roof'), ('Acme, Inc.', 'Acme'), ('Ltd', 'Ltd'), ('FTL Group SRL', 'FTL Group'),
    ])
    def test_company_name(self, name, expected):
        assert templating.company_name(name) == expected

    def test_values_never_spin(self):
        template = SimpleNamespace(subject='Hi', body='{{finding}}')
        assert templating.render_for_lead(template, lead_like(), {'finding': 'use {a|b}'})[1] == 'use {a|b}'

    @pytest.mark.parametrize('raw', ['text', {'bad name': 'x'}, {'x': ['list']}, {'x': 'y' * 2001}])
    def test_clean_variables_refuses(self, raw):
        with pytest.raises(ValueError):
            templating.clean_variables(raw)


@pytest.mark.django_db
class TestDrafts:
    @pytest.fixture
    def admin(self):
        status()
        return AdminUserFactory()

    @pytest.fixture
    def template(self):
        return EmailTemplate.objects.create(name='Inactive', key='inactive', subject='About {{company}}', body=BODY)

    def test_unedited_drafts_follow_the_template(self, admin, template):
        Mailbox.objects.create(email='contact@webftl.com', refresh_token='r', is_default=True)
        lead = LeadFactory(name='Roof Ltd', contact_name='Bob')
        other = LeadFactory(name='Pipe Ltd', contact_name='Ann')
        kept = outbox.create_draft_from_template(lead, template, variables={'finding': 'X.'})
        edited = outbox.create_draft_from_template(other, template, variables={'finding': 'Y.'})
        outbox.update_draft(edited, body='My own words')
        assert edited.template_edited
        template.subject = 'News for {{company}}'
        template.save()
        assert outbox.rerender_drafts(template) == 1
        kept.refresh_from_db()
        edited.refresh_from_db()
        assert kept.subject == 'News for Roof' and edited.body == 'My own words'

    def test_settings_pages(self, client, admin, template):
        client.force_login(admin)
        lead = LeadFactory(name='Roof Ltd')
        outbox.create_draft_from_template(lead, template, variables={'finding': 'Quiet.'})
        page = client.get(reverse('settings_email_templates'))
        assert page.status_code == 200 and b'inactive' in page.content
        assert client.get(reverse('email_template_edit', args=[template.pk])).status_code == 200
        assert client.get(reverse('email_template_add')).status_code == 200
        preview = client.post(reverse('email_template_preview'), {
            'subject': 'Hi {{company}}', 'body': '{{finding}}', 'template_pk': template.pk, 'preview_lead': lead.pk,
        })
        assert b'Quiet.' in preview.content and b'Hi Roof' in preview.content

    def test_add_edit_and_bad_syntax(self, client, admin):
        client.force_login(admin)
        data = {'name': 'Follow-up', 'key': 'follow_up', 'subject': 'Re', 'body': '{{#x}}open', 'is_active': 'on'}
        assert client.post(reverse('email_template_add'), data).status_code == 400
        data['body'] = 'Just checking in.'
        response = client.post(reverse('email_template_add'), data)
        assert response.status_code == 302
        assert EmailTemplate.objects.get(key='follow_up').body == 'Just checking in.'

    def test_used_template_is_kept_inactive(self, client, admin, template):
        client.force_login(admin)
        outbox.create_draft_from_template(LeadFactory(), template, variables={'finding': 'X.'})
        client.post(reverse('email_template_delete', args=[template.pk]))
        template.refresh_from_db()
        assert not template.is_active
        unused = EmailTemplate.objects.create(name='Old', key='old', subject='a', body='b')
        client.post(reverse('email_template_delete', args=[unused.pk]))
        assert not EmailTemplate.objects.filter(pk=unused.pk).exists()

    def test_dropdown_on_the_draft(self, client, admin, template):
        client.force_login(admin)
        lead = LeadFactory(name='Roof Ltd', contact_name='')
        draft = outbox.create_draft(lead, subject='', body='')
        draft.variables = {'finding': 'Quiet.'}
        draft.save()
        assert client.get(reverse('lead_detail', args=[lead.pk])).status_code == 200
        client.post(reverse('lead_email_template', args=[lead.pk, draft.pk]), {'template': template.pk})
        draft.refresh_from_db()
        assert draft.template == template and draft.subject == 'About Roof' and 'Quiet.' in draft.body
        page = client.get(reverse('lead_detail', args=[lead.pk]))
        assert b'draft-template' in page.content

    def test_dropdown_refuses_when_a_variable_is_missing(self, client, admin, template):
        client.force_login(admin)
        lead = LeadFactory()
        draft = outbox.create_draft(lead, subject='a', body='b')
        response = client.post(reverse('lead_email_template', args=[lead.pk, draft.pk]), {'template': template.pk})
        assert response.status_code == 400 and b'finding' in response.content

    def test_import_with_template(self, admin, template):
        result = imports.import_lead(admin, {
            'name': 'Roof Ltd', 'email': 'a@roof.co.uk', 'template': 'inactive', 'variables': {'finding': 'Quiet.'},
        })
        draft = ClientMessage.objects.get(pk=result['draft_id'])
        assert draft.template == template and draft.variables == {'finding': 'Quiet.'}

    def test_import_refuses_both_draft_and_template(self, admin, template):
        from django.core.exceptions import ValidationError

        with pytest.raises(ValidationError):
            imports.import_lead(admin, {
                'name': 'X', 'email': 'a@x.co.uk', 'template': 'inactive', 'draft': {'subject': 'a', 'body': 'b'},
            })
