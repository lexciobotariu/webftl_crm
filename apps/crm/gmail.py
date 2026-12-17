"""The Gmail API, spoken with httpx (no Google SDK).

One scope, ``gmail.modify``: send, read the threads the CRM started, and put
the "CRM" label on them. Access tokens last an hour and are cached; the
refresh token stays encrypted on the Mailbox.
"""
import base64
from urllib.parse import urlencode

import httpx
from django.conf import settings
from django.core.cache import cache

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
API = 'https://gmail.googleapis.com/gmail/v1/users/me'
SCOPE = 'https://www.googleapis.com/auth/gmail.modify'
LABEL_NAME = 'CRM'
TIMEOUT = 20


class GmailError(Exception):
    """Google refused or could not be reached; the message says why, for the person."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def configured():
    return bool(settings.GOOGLE_OAUTH_CLIENT_ID and settings.GOOGLE_OAUTH_CLIENT_SECRET)


def authorize_url(redirect_uri, state, login_hint=''):
    params = {
        'client_id': settings.GOOGLE_OAUTH_CLIENT_ID,
        'redirect_uri': redirect_uri,
        'response_type': 'code',
        'scope': SCOPE,
        'access_type': 'offline',
        # Always ask, so Google sends a refresh token even for a mailbox connected before.
        'prompt': 'consent',
        'include_granted_scopes': 'true',
        'state': state,
    }
    if login_hint:
        params['login_hint'] = login_hint
    return f'{AUTH_URL}?{urlencode(params)}'


def _post_token(data):
    try:
        response = httpx.post(TOKEN_URL, data={
            'client_id': settings.GOOGLE_OAUTH_CLIENT_ID,
            'client_secret': settings.GOOGLE_OAUTH_CLIENT_SECRET,
            **data,
        }, timeout=TIMEOUT)
    except httpx.HTTPError as error:
        raise GmailError(f'Could not reach Google: {error}') from None
    body = response.json() if response.content else {}
    if response.status_code != 200:
        reason = body.get('error_description') or body.get('error') or response.text[:200]
        raise GmailError(f'Google refused: {reason}', status=response.status_code)
    return body


def exchange_code(code, redirect_uri):
    """The tokens for an authorization code: ``access_token``, ``refresh_token``, ``expires_in``."""
    return _post_token({'code': code, 'redirect_uri': redirect_uri, 'grant_type': 'authorization_code'})


def revoke(refresh_token):
    try:
        httpx.post(REVOKE_URL, data={'token': refresh_token}, timeout=TIMEOUT)
    except httpx.HTTPError:
        pass


class Gmail:
    """Calls for one connected mailbox."""

    def __init__(self, mailbox=None, access_token=None):
        self.mailbox = mailbox
        self._token = access_token

    def _cache_key(self):
        return f'gmail-token:{self.mailbox.pk}'

    def access_token(self, refresh=False):
        if self._token and not refresh:
            return self._token
        if not refresh:
            cached = cache.get(self._cache_key())
            if cached:
                self._token = cached
                return cached
        body = _post_token({'refresh_token': self.mailbox.refresh_token, 'grant_type': 'refresh_token'})
        self._token = body['access_token']
        cache.set(self._cache_key(), self._token, timeout=max(60, int(body.get('expires_in', 3600)) - 300))
        return self._token

    def call(self, method, path, retry=True, **kwargs):
        try:
            response = httpx.request(
                method, f'{API}{path}', headers={'Authorization': f'Bearer {self.access_token()}'},
                timeout=TIMEOUT, **kwargs,
            )
        except httpx.HTTPError as error:
            raise GmailError(f'Could not reach Gmail: {error}') from None
        if response.status_code == 401 and retry and self.mailbox is not None:
            self.access_token(refresh=True)
            return self.call(method, path, retry=False, **kwargs)
        if response.status_code >= 400:
            try:
                reason = response.json().get('error', {}).get('message') or response.text[:200]
            except ValueError:
                reason = response.text[:200]
            raise GmailError(f'Gmail answered {response.status_code}: {reason}', status=response.status_code)
        return response.json() if response.content else {}

    def profile(self):
        """``emailAddress`` and the current ``historyId``."""
        return self.call('GET', '/profile')

    def ensure_label(self):
        """The id of the "CRM" label, made when missing."""
        for label in self.call('GET', '/labels').get('labels', []):
            if label.get('name') == LABEL_NAME:
                return label['id']
        return self.call('POST', '/labels', json={
            'name': LABEL_NAME, 'labelListVisibility': 'labelShow', 'messageListVisibility': 'show',
        })['id']

    def send(self, raw_bytes, thread_id=''):
        """Send a MIME message. Returns ``{'id', 'threadId'}``."""
        body = {'raw': base64.urlsafe_b64encode(raw_bytes).decode()}
        if thread_id:
            body['threadId'] = thread_id
        return self.call('POST', '/messages/send', json=body)

    def add_label(self, message_id, label_id):
        if label_id:
            self.call('POST', f'/messages/{message_id}/modify', json={'addLabelIds': [label_id]})

    def history(self, start_history_id):
        """New messages since ``start_history_id``: ``(messages [{id, threadId}], latest history id)``."""
        messages, page, latest = [], None, start_history_id
        while True:
            params = {'startHistoryId': start_history_id, 'historyTypes': 'messageAdded', 'maxResults': 500}
            if page:
                params['pageToken'] = page
            body = self.call('GET', '/history', params=params)
            for entry in body.get('history', []):
                for added in entry.get('messagesAdded', []):
                    messages.append(added['message'])
            latest = body.get('historyId', latest)
            page = body.get('nextPageToken')
            if not page:
                return messages, latest

    def search(self, query):
        """Messages matching a Gmail search (first page is enough here): ``[{id, threadId}]``."""
        return self.call('GET', '/messages', params={'q': query, 'maxResults': 100}).get('messages', [])

    def headers(self, message_id):
        """Only the From, To and Cc of a message (cheap), as ``{name: value}``."""
        data = self.call('GET', f'/messages/{message_id}', params=[
            ('format', 'metadata'), ('metadataHeaders', 'From'), ('metadataHeaders', 'To'), ('metadataHeaders', 'Cc'),
        ])
        headers = data.get('payload', {}).get('headers', [])
        return {header['name']: header['value'] for header in headers}

    def message(self, message_id):
        return self.call('GET', f'/messages/{message_id}', params={'format': 'full'})
