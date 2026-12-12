"""Which URLs an access token issued for /mcp may be used on (RFC 8707 audience check).

Agents ask for tokens with ``resource=https://<host>/mcp``. django-oauth-toolkit
then accepts the token only under that URL, which shut out the CRM's own REST
API (``POST /api/leads/import``) although it is the same service and the
same sign-in. A token for ``https://<host>/mcp`` is valid on ``/mcp`` and on
``https://<host>/api/…``; nothing else changes (other hosts stay refused).
"""
from urllib.parse import urlsplit

from oauth2_provider.oauth2_validators import validate_resource_as_url_prefix

API_PREFIX = '/api/'


def validate_resource(audience_uri, resources):
    if validate_resource_as_url_prefix(audience_uri, resources):
        return True
    audience = urlsplit(audience_uri or '')
    if not audience.path.startswith(API_PREFIX):
        return False
    for resource in resources or []:
        granted = urlsplit(resource)
        if granted.path.rstrip('/') == '/mcp' and (granted.scheme, granted.netloc) == (audience.scheme, audience.netloc):
            return True
    return False
