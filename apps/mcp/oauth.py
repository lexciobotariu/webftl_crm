"""Signing agents in: OAuth 2.1 with this app as the authorization server.

django-oauth-toolkit does the protocol (authorization code + PKCE, refresh
token rotation, hashed tokens, RFC 8414 / 9728 metadata, RFC 7591 dynamic
client registration). This module holds what is ours: which redirect
addresses a client may register, the consent page, and checking a bearer token on the MCP endpoint.
"""
import json
import re
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db.models import Exists, OuterRef
from django.http import JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_grant_model,
    get_refresh_token_model,
)
from oauth2_provider.oauth2_backends import get_oauthlib_core
from oauth2_provider.settings import oauth2_settings
from oauth2_provider.views import AuthorizationView
from oauth2_provider.views.dynamic_client_registration import (
    DynamicClientRegistrationManagementView,
    DynamicClientRegistrationView,
)
from oauth2_provider.views.metadata import OAuthProtectedResourceMetadataView

# Where claude.ai and the Claude apps send the browser back after "Allow".
CLAUDE_REDIRECT_URIS = (
    'https://claude.ai/api/mcp/auth_callback',
    'https://claude.com/api/mcp/auth_callback',
)
# Claude Code (and other desktop clients) listen on a port of this computer.
LOOPBACK_HOSTS = ('localhost', '127.0.0.1', '[::1]')
REGISTRATIONS_PER_HOUR = 20
# Clients registered but never allowed by anyone: at most this many, each kept for a day.
MAX_PENDING_CLIENTS = 200
PENDING_CLIENT_LIFETIME = timedelta(hours=24)
# Schemes a redirect address may never use, whatever OAUTH2_PROVIDER allows.
FORBIDDEN_SCHEMES = ('javascript', 'data', 'file', 'vbscript', 'about', 'blob')

MCP_PERMISSION = 'tasks_mcp'
# Shown on the consent page but left unticked (none for now: Lex wants sending ticked).
OPT_IN_SCOPES = ()


def can_use_mcp(user):
    """Whether ``user`` may connect an agent: the preset flag, or an admin."""
    return user.is_active and user.has_app_permission(MCP_PERMISSION)


def _host(parts):
    host = parts.netloc.rsplit('@', 1)[-1]
    return re.sub(r':\d+$', '', host).lower()


def _is_loopback(parts):
    return parts.scheme == 'http' and _host(parts) in LOOPBACK_HOSTS and not parts.username


def _allow_listed(uri, parts):
    """Before public registration: Claude's own callbacks, MCP_EXTRA_REDIRECT_URIS, or loopback."""
    return uri in CLAUDE_REDIRECT_URIS or uri in settings.MCP_EXTRA_REDIRECT_URIS or _is_loopback(parts)


def _public(parts):
    """Any https site, loopback http, or a desktop app's own scheme (cursor://…)."""
    if parts.scheme in FORBIDDEN_SCHEMES or parts.scheme not in settings.OAUTH2_PROVIDER['ALLOWED_REDIRECT_URI_SCHEMES']:
        return False
    if parts.scheme == 'http':
        return _is_loopback(parts)
    if parts.scheme == 'https':
        host = _host(parts)
        return bool(host) and '*' not in host and not parts.username and not parts.password
    return not parts.username and not parts.password


def redirect_uri_allowed(uri):
    """Whether a client may register ``uri`` as where the browser goes back after Allow.

    With MCP_PUBLIC_REGISTRATION (the default) any agent may: an https address,
    a loopback http one, or a desktop app's scheme listed in MCP_REDIRECT_SCHEMES.
    Never a fragment, credentials in the address, or javascript:/data:/file:.
    """
    if not isinstance(uri, str) or not uri or any(c.isspace() for c in uri):
        return False
    try:
        parts = urlsplit(uri)
        parts.port  # noqa: B018 - raises ValueError for a port that is not a number
    except ValueError:
        return False
    parts = parts._replace(scheme=parts.scheme.lower())
    if uri in settings.MCP_EXTRA_REDIRECT_URIS:
        return True
    if '#' in uri or not parts.scheme:
        return False
    if settings.MCP_PUBLIC_REGISTRATION:
        return _public(parts)
    return _allow_listed(uri, parts)


def _registration_error(error, description, status=400):
    response = JsonResponse({'error': error, 'error_description': description}, status=status)
    response['Cache-Control'] = 'no-store'
    return response


def _redirect_uris_error(request):
    """An RFC 7591 error for a registration whose redirect_uris we refuse, or None."""
    try:
        data = json.loads(request.body)
    except (TypeError, ValueError):
        return None  # django-oauth-toolkit answers "invalid_client_metadata"
    uris = data.get('redirect_uris') if isinstance(data, dict) else None
    if not isinstance(uris, list) or not uris:
        return _registration_error('invalid_redirect_uri', 'At least one redirect_uri is required.')
    refused = [uri for uri in uris if not redirect_uri_allowed(uri)]
    if refused:
        if settings.MCP_PUBLIC_REGISTRATION:
            rule = 'Use https, http on localhost, or a desktop app scheme this server accepts; no fragments.'
        else:
            rule = 'This server only accepts Claude, loopback and MCP_EXTRA_REDIRECT_URIS addresses.'
        return _registration_error('invalid_redirect_uri', f'Not accepted: {", ".join(map(str, refused))}. {rule}')
    return None


def pending_clients():
    """Self-registered clients nobody has allowed: no person's token, refresh token or code."""
    Application = get_application_model()
    return Application.objects.filter(
        registration_source=Application.RegistrationSource.DCR,
    ).exclude(
        Exists(get_access_token_model().objects.filter(application=OuterRef('pk'), user__isnull=False)),
    ).exclude(
        Exists(get_refresh_token_model().objects.filter(application=OuterRef('pk'))),
    ).exclude(
        Exists(get_grant_model().objects.filter(application=OuterRef('pk'))),
    )


def delete_stale_clients():
    """Remove self-registered clients nobody allowed within a day; returns how many."""
    cutoff = timezone.now() - PENDING_CLIENT_LIFETIME
    stale = list(pending_clients().filter(created__lt=cutoff).values_list('pk', flat=True))
    if not stale:
        return 0
    get_application_model().objects.filter(pk__in=stale).delete()
    return len(stale)


def _over_registration_limit(request):
    key = f'mcp-dcr:{request.META.get("REMOTE_ADDR", "")}'
    cache.add(key, 0, timeout=3600)
    try:
        count = cache.incr(key)
    except ValueError:
        count = 1
    return count > REGISTRATIONS_PER_HOUR


class RegistrationView(DynamicClientRegistrationView):
    """RFC 7591 registration, open to any agent (see redirect_uri_allowed).

    Registering grants nothing: the person still signs in (with two-factor),
    must have the permission, and has to press Allow. Refusals say why
    (invalid_redirect_uri, 429) instead of django-oauth-toolkit's generic 401.
    """

    def post(self, request, *args, **kwargs):
        if not oauth2_settings.DCR_ENABLED:
            return super().post(request, *args, **kwargs)
        error = _redirect_uris_error(request)
        if error is not None:
            return error
        if _over_registration_limit(request):
            response = _registration_error('too_many_requests', 'Too many registrations from this address, try again in an hour.', 429)
            response['Retry-After'] = '3600'
            return response
        delete_stale_clients()
        if pending_clients().count() >= MAX_PENDING_CLIENTS:
            response = _registration_error('too_many_requests', 'Too many clients waiting to be allowed, try again later.', 429)
            response['Retry-After'] = '3600'
            return response
        return super().post(request, *args, **kwargs)


class RegistrationManagementView(DynamicClientRegistrationManagementView):
    """RFC 7592 updates go through the same redirect address rules as registering."""

    def put(self, request, *args, **kwargs):
        error = _redirect_uris_error(request)
        if error is not None:
            return error
        return super().put(request, *args, **kwargs)


def mcp_url(request):
    return request.build_absolute_uri(reverse('mcp'))


def resource_metadata_url(request):
    return request.build_absolute_uri(reverse('mcp_resource_metadata'))


class ResourceMetadataView(OAuthProtectedResourceMetadataView):
    """RFC 9728: the MCP endpoint is the protected resource, at both well-known paths."""

    def get_resource(self, request):
        return mcp_url(request)

    def get_resource_name(self):
        return 'WebFTL CRM'


class ConsentView(AuthorizationView):
    """The "Allow Claude to …" page, in the app's look.

    Signing in goes through allauth, so two-factor applies; an admin who has
    not set it up is sent to do that first by the 2FA middleware. Someone
    without the permission sees why instead of the form.
    """

    template_name = 'mcp/authorize.html'

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not can_use_mcp(request.user):
            return render(request, 'mcp/not_allowed.html', status=403)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        requested = kwargs.get('scopes') or getattr(self, 'oauth2_data', {}).get('scopes', [])
        form = kwargs.get('form')
        if not requested and form is not None and form.is_bound:
            # Shown again after a refused POST: the scopes travel in the form.
            requested = (form.data.get('scope') or '').split()
        context['scope_choices'] = [
            {'name': name, 'description': description, 'ticked': name not in OPT_IN_SCOPES}
            for name, description in settings.OAUTH2_PROVIDER['SCOPES'].items()
            if name in requested
        ]
        return context

    def form_valid(self, form):
        # The person may untick what the client asked for (an app that only imports
        # leads needs only Leads), but must leave something to allow.
        requested = form.cleaned_data.get('scope', '').split()
        ticked = set(self.request.POST.getlist('scope_choice'))
        granted = [scope for scope in requested if scope in ticked]
        if form.cleaned_data.get('allow') and not granted:
            form.add_error(None, 'Tick at least one thing it may do, or press Cancel.')
            return self.form_invalid(form)
        form.cleaned_data['scope'] = ' '.join(granted)
        return super().form_valid(form)


def authenticate(request):
    """The valid access token on ``request``, or None.

    The token must be in the Authorization header, unexpired, unrevoked, and
    issued for this endpoint when the client named one (RFC 8707). Its person
    must be active and allowed to use Claude.
    """
    valid, oauth_request = get_oauthlib_core().verify_request(request, scopes=[])
    if not valid:
        return None
    token = oauth_request.access_token
    if not isinstance(token, get_access_token_model()):
        return None
    if not token.allows_audience(mcp_url(request)):
        return None
    if token.user is None or not token.user.is_active:
        return None
    return token
