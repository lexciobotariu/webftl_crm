"""Connecting Claude: discovery, client registration, consent, tokens, disconnecting."""
import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_refresh_token_model,
)

from apps.accounts.factories import UserFactory
from apps.mcp.oauth import redirect_uri_allowed

from .conftest import McpClient, make_application, make_token

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    from django.core.cache import cache
    cache.clear()

CLAUDE_CALLBACK = 'https://claude.ai/api/mcp/auth_callback'


class TestDiscovery:
    def test_protected_resource_metadata(self, client):
        for path in ('/.well-known/oauth-protected-resource', '/.well-known/oauth-protected-resource/mcp'):
            data = client.get(path).json()
            assert data['resource'] == 'http://testserver/mcp'
            assert data['authorization_servers'] == ['http://testserver']
            assert set(data['scopes_supported']) == {'tasks:read', 'tasks:write', 'time', 'leads:read', 'leads:write', 'leads:send'}

    def test_authorization_server_metadata(self, client):
        data = client.get('/.well-known/oauth-authorization-server').json()
        assert data['issuer'] == 'http://testserver'
        assert data['authorization_endpoint'] == 'http://testserver/oauth/authorize/'
        assert data['token_endpoint'] == 'http://testserver/oauth/token/'
        assert data['registration_endpoint'] == 'http://testserver/oauth/register/'
        assert data['code_challenge_methods_supported'] == ['S256']
        assert data['response_types_supported'] == ['code']
        assert 'none' in data['token_endpoint_auth_methods_supported']


class TestRedirectAllowList:
    """With MCP_PUBLIC_REGISTRATION (the default) any agent may register a safe address."""

    @pytest.mark.parametrize('uri', [
        CLAUDE_CALLBACK,
        'https://claude.com/api/mcp/auth_callback',
        'http://localhost:33418/callback',
        'http://127.0.0.1:5000/cb',
        'http://localhost/callback',
        'https://grok.com/oauth/callback',
        'https://agent.example/cb?state=1',
        'cursor://anysphere.cursor-mcp/oauth/callback',
        'VSCODE://vscode.github-authentication/did-authenticate',
    ])
    def test_allowed(self, uri):
        assert redirect_uri_allowed(uri)

    @pytest.mark.parametrize('uri', [
        'http://evil.example/callback',
        'https://evil.example/cb#fragment',
        'https://user:pass@evil.example/cb',
        'https://*.evil.example/cb',
        'https:///no-host',
        'http://localhost.evil.example/cb',
        'http://user@localhost:80@evil.example/cb',
        'http://localhost:abc/cb',
        'javascript:alert(1)',
        'data:text/html,hi',
        'file:///etc/passwd',
        'myapp://callback',
        'https://evil.example/cb https://other.example/cb',
        '',
        None,
    ])
    def test_refused(self, uri):
        assert not redirect_uri_allowed(uri)

    @pytest.mark.parametrize('uri', [
        CLAUDE_CALLBACK, 'http://localhost:33418/callback', 'https://listed.example/cb',
    ])
    def test_allow_list_only_when_public_registration_is_off(self, settings, uri):
        settings.MCP_PUBLIC_REGISTRATION = False
        settings.MCP_EXTRA_REDIRECT_URIS = ['https://listed.example/cb']
        assert redirect_uri_allowed(uri)

    @pytest.mark.parametrize('uri', [
        'https://grok.com/oauth/callback', 'cursor://anysphere.cursor-mcp/oauth/callback',
        'https://claude.ai.evil.example/api/mcp/auth_callback', 'https://localhost:3000/callback',
    ])
    def test_others_refused_when_public_registration_is_off(self, settings, uri):
        settings.MCP_PUBLIC_REGISTRATION = False
        assert not redirect_uri_allowed(uri)


def register(client, redirect_uris, **extra):
    return client.post('/oauth/register/', data={
        'client_name': 'Claude', 'redirect_uris': redirect_uris,
        'grant_types': ['authorization_code', 'refresh_token'], 'response_types': ['code'],
        'token_endpoint_auth_method': 'none', **extra,
    }, content_type='application/json')


class TestRegistration:
    def test_claude_can_register(self, client):
        response = register(client, [CLAUDE_CALLBACK])
        assert response.status_code == 201, response.content
        data = response.json()
        app = get_application_model().objects.get(client_id=data['client_id'])
        assert app.client_type == 'public' and app.name == 'Claude'

    def test_any_agent_can_register(self, client):
        response = register(client, ['https://grok.com/oauth/callback'], client_name='Grok Bot')
        assert response.status_code == 201, response.content
        app = get_application_model().objects.get(client_id=response.json()['client_id'])
        assert app.name == 'Grok Bot' and app.redirect_uris == 'https://grok.com/oauth/callback'

    def test_desktop_scheme_can_register(self, client):
        response = register(client, ['cursor://anysphere.cursor-mcp/oauth/callback'], client_name='Cursor')
        assert response.status_code == 201, response.content

    def test_unsafe_redirects_get_invalid_redirect_uri(self, client):
        for uris in (['http://evil.example/cb'], [CLAUDE_CALLBACK, 'javascript:alert(1)'],
                     ['https://evil.example/cb#x'], []):
            response = register(client, uris)
            assert response.status_code == 400, uris
            assert response.json()['error'] == 'invalid_redirect_uri'
        assert not get_application_model().objects.exists()

    def test_allow_list_mode_refuses_others(self, client, settings):
        settings.MCP_PUBLIC_REGISTRATION = False
        response = register(client, ['https://grok.com/oauth/callback'])
        assert response.status_code == 400 and response.json()['error'] == 'invalid_redirect_uri'
        assert register(client, [CLAUDE_CALLBACK]).status_code == 201

    def test_registrations_are_rate_limited(self, client, monkeypatch):
        from django.core.cache import cache

        from apps.mcp import oauth

        cache.clear()
        monkeypatch.setattr(oauth, 'REGISTRATIONS_PER_HOUR', 2)
        assert register(client, [CLAUDE_CALLBACK]).status_code == 201
        assert register(client, [CLAUDE_CALLBACK]).status_code == 201
        response = register(client, [CLAUDE_CALLBACK])
        assert response.status_code == 429 and response['Retry-After'] == '3600'

    def test_pending_clients_are_capped(self, client, monkeypatch):
        from apps.mcp import oauth

        monkeypatch.setattr(oauth, 'MAX_PENDING_CLIENTS', 2)
        make_application(name='one')
        make_application(name='two')
        assert register(client, [CLAUDE_CALLBACK]).status_code == 429
        # A client someone allowed no longer counts as pending.
        make_token(UserFactory(), application=get_application_model().objects.get(name='one'))
        assert register(client, [CLAUDE_CALLBACK]).status_code == 201

    def test_update_follows_the_same_rules(self, client):
        data = register(client, ['https://grok.com/oauth/callback'], client_name='Grok Bot').json()
        auth = {'HTTP_AUTHORIZATION': f'Bearer {data["registration_access_token"]}'}
        url = f'/oauth/register/{data["client_id"]}/'
        body = {'client_name': 'Grok Bot', 'redirect_uris': ['javascript:alert(1)'],
                'grant_types': ['authorization_code', 'refresh_token'], 'response_types': ['code'],
                'token_endpoint_auth_method': 'none'}
        response = client.put(url, data=body, content_type='application/json', **auth)
        assert response.status_code == 400 and response.json()['error'] == 'invalid_redirect_uri'
        body['redirect_uris'] = ['https://grok.com/oauth/callback2']
        assert client.put(url, data=body, content_type='application/json', **auth).status_code == 200


class TestCleanup:
    def _age(self, app, hours):
        from datetime import timedelta

        from django.utils import timezone
        type(app).objects.filter(pk=app.pk).update(created=timezone.now() - timedelta(hours=hours))

    def test_unused_clients_are_deleted_after_a_day(self, client):
        from django.core.management import call_command

        Application = get_application_model()
        stale, fresh, used, manual = (make_application(name=n) for n in ('stale', 'fresh', 'used', 'manual'))
        Application.objects.filter(pk=manual.pk).update(registration_source=Application.RegistrationSource.MANUAL)
        make_token(UserFactory(), application=used)
        for app in (stale, used, manual):
            self._age(app, 25)
        self._age(fresh, 2)
        call_command('cleanup_mcp_clients')
        assert set(Application.objects.values_list('name', flat=True)) == {'fresh', 'used', 'manual'}

    def test_registering_also_cleans_up(self, client):
        stale = make_application(name='stale')
        self._age(stale, 25)
        assert register(client, [CLAUDE_CALLBACK]).status_code == 201
        assert not get_application_model().objects.filter(name='stale').exists()


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return verifier, challenge


def authorize_params(client_id, challenge, scope='tasks:read tasks:write time'):
    return {
        'response_type': 'code', 'client_id': client_id, 'redirect_uri': CLAUDE_CALLBACK,
        'scope': scope, 'state': 'xyz', 'code_challenge': challenge, 'code_challenge_method': 'S256',
        'resource': 'http://testserver/mcp',
    }


class TestConsentAndTokens:
    def test_signed_out_person_is_sent_to_sign_in(self, client):
        app = make_application()
        _, challenge = pkce()
        response = client.get('/oauth/authorize/', authorize_params(app.client_id, challenge))
        assert response.status_code == 302
        assert response['Location'].startswith('/accounts/login/')

    def test_sign_in_form_returns_to_the_consent_page(self, client):
        page = client.get('/accounts/login/', {'next': '/oauth/authorize/?client_id=x'})
        assert b'name="next" value="/oauth/authorize/?client_id=x"' in page.content

    def test_full_flow(self, client, member, project):
        client_id = register(client, [CLAUDE_CALLBACK]).json()['client_id']
        verifier, challenge = pkce()
        client.force_login(member)
        params = authorize_params(client_id, challenge)

        page = client.get('/oauth/authorize/', params)
        assert page.status_code == 200
        assert b'Connect Claude to WebFTL CRM?' in page.content
        assert page.context['scope_choices'][0]['name'] == 'tasks:read'

        form = {
            **page.context['form'].initial, 'allow': 'Authorize', 'scope_choice': ['tasks:read', 'tasks:write', 'time'],
        }
        form = {key: value for key, value in form.items() if value is not None}
        response = client.post('/oauth/authorize/', form)
        assert response.status_code == 302
        location = urlsplit(response['Location'])
        assert f'{location.scheme}://{location.netloc}{location.path}' == CLAUDE_CALLBACK
        query = parse_qs(location.query)
        assert query['state'] == ['xyz']

        client.logout()
        tokens = client.post('/oauth/token/', {
            'grant_type': 'authorization_code', 'code': query['code'][0], 'redirect_uri': CLAUDE_CALLBACK,
            'client_id': client_id, 'code_verifier': verifier, 'resource': 'http://testserver/mcp',
        })
        assert tokens.status_code == 200, tokens.content
        tokens = tokens.json()
        assert tokens['expires_in'] == 3600
        assert set(tokens['scope'].split()) == {'tasks:read', 'tasks:write', 'time'}

        mcp = McpClient(client, tokens['access_token'])
        created = mcp.call('create_task', project=project.key, title='From Claude')
        assert created['isError'] is False

        refreshed = client.post('/oauth/token/', {
            'grant_type': 'refresh_token', 'refresh_token': tokens['refresh_token'], 'client_id': client_id,
        })
        assert refreshed.status_code == 200, refreshed.content
        assert refreshed.json()['refresh_token'] != tokens['refresh_token']
        # The old access token died with the rotation; reusing the old refresh token fails.
        assert client.post('/oauth/token/', {
            'grant_type': 'refresh_token', 'refresh_token': tokens['refresh_token'], 'client_id': client_id,
        }).status_code == 400

    def test_nothing_ticked_is_refused(self, client, member):
        app = make_application()
        _verifier, challenge = pkce()
        client.force_login(member)
        page = client.get('/oauth/authorize/', authorize_params(app.client_id, challenge))
        form = {k: v for k, v in page.context['form'].initial.items() if v is not None}
        response = client.post('/oauth/authorize/', {**form, 'allow': 'Authorize'})  # nothing ticked
        assert response.status_code == 200
        assert b'Tick at least one thing it may do' in response.content
        assert len(response.context['scope_choices']) == 3

    def test_sending_is_a_separate_ticked_choice(self, client, member):
        app = make_application(name='Social audit')
        _verifier, challenge = pkce()
        client.force_login(member)
        page = client.get('/oauth/authorize/', authorize_params(
            app.client_id, challenge, scope='leads:read leads:write leads:send',
        ))
        ticked = {choice['name']: choice['ticked'] for choice in page.context['scope_choices']}
        assert ticked == {'leads:read': True, 'leads:write': True, 'leads:send': True}

    def test_leads_only_connection(self, client, member):
        """An app allowed only Leads (an audit script) sees the lead tools and nothing of tasks."""
        app = make_application(name='Social audit')
        verifier, challenge = pkce()
        client.force_login(member)
        page = client.get('/oauth/authorize/', authorize_params(
            app.client_id, challenge, scope='tasks:read tasks:write time leads:read leads:write',
        ))
        assert [choice['name'] for choice in page.context['scope_choices']] == [
            'tasks:read', 'tasks:write', 'time', 'leads:read', 'leads:write',
        ]
        form = {k: v for k, v in page.context['form'].initial.items() if v is not None}
        response = client.post(
            '/oauth/authorize/', {**form, 'allow': 'Authorize', 'scope_choice': ['leads:read', 'leads:write']},
        )
        code = parse_qs(urlsplit(response['Location']).query)['code'][0]
        tokens = client.post('/oauth/token/', {
            'grant_type': 'authorization_code', 'code': code, 'redirect_uri': CLAUDE_CALLBACK,
            'client_id': app.client_id, 'code_verifier': verifier,
        }).json()
        assert set(tokens['scope'].split()) == {'leads:read', 'leads:write'}
        names = {tool['name'] for tool in McpClient(client, tokens['access_token']).rpc('tools/list')['result']['tools']}
        assert 'create_lead' in names and 'list_leads' in names
        assert not names & {'search_tasks', 'create_task', 'start_timer'}

    def test_without_pkce_is_refused(self, client, member):
        app = make_application()
        client.force_login(member)
        params = authorize_params(app.client_id, 'x')
        del params['code_challenge'], params['code_challenge_method']
        response = client.get('/oauth/authorize/', params)
        assert response.status_code in (302, 400)
        if response.status_code == 302:
            assert 'error=' in response['Location']

    def test_unregistered_redirect_is_refused(self, client, member):
        app = make_application()
        _, challenge = pkce()
        client.force_login(member)
        params = {**authorize_params(app.client_id, challenge), 'redirect_uri': 'https://evil.example/cb'}
        response = client.get('/oauth/authorize/', params)
        assert response.status_code == 400

    def test_person_without_the_flag_sees_why(self, client):
        app = make_application()
        _, challenge = pkce()
        client.force_login(UserFactory())
        response = client.get('/oauth/authorize/', authorize_params(app.client_id, challenge))
        assert response.status_code == 403
        assert b'Use from Claude' in response.content


class TestConnectedApps:
    def test_security_page_lists_and_disconnects(self, client, member):
        make_token(member)
        client.force_login(member)
        page = client.get('/accounts/2fa/')
        assert b'Connected apps' in page.content and b'Claude' in page.content
        assert b'http://testserver/mcp' in page.content

        app = get_application_model().objects.get()
        response = client.post(f'/security/connected-apps/{app.client_id}/disconnect/')
        assert response.status_code == 302
        assert not get_access_token_model().objects.filter(user=member).exists()
        assert not get_refresh_token_model().objects.filter(user=member).exists()

    def test_disconnect_touches_only_my_tokens(self, client, member):
        other = UserFactory()
        app = make_application()
        make_token(member, application=app)
        make_token(other, application=app)
        client.force_login(member)
        client.post(f'/security/connected-apps/{app.client_id}/disconnect/')
        assert get_access_token_model().objects.filter(user=other).exists()

    def test_security_page_without_the_flag(self, client):
        client.force_login(UserFactory())
        assert b'Use from Claude' in client.get('/accounts/2fa/').content
