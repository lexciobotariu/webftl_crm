import os
import warnings
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

load_dotenv()


def env_value(name, default=''):
    """An environment variable with surrounding quotes removed.

    ``.env`` loaders strip quotes, but ``docker --env-file`` and some hosting
    panels keep them as part of the value, so ``"WebFTL <a@b.ro>"`` arrives with
    its quotes. Either spelling gives the same result here.
    """
    value = os.getenv(name, default).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        value = value[1:-1].strip()
    return value


BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.getenv('DEBUG', 'False') == 'True'

_secret_key = os.getenv('SECRET_KEY')
if not _secret_key:
    if DEBUG:
        SECRET_KEY = 'dev-secret-key'
    else:
        raise ImproperlyConfigured('SECRET_KEY environment variable is required when DEBUG is False')
else:
    SECRET_KEY = _secret_key

_fernet_key = os.getenv('FERNET_KEY')
if not _fernet_key:
    if DEBUG:
        # Ephemeral per-process key — encrypted tokens won't survive restarts.
        from cryptography.fernet import Fernet
        FERNET_KEYS = [Fernet.generate_key().decode()]
    else:
        raise ImproperlyConfigured('FERNET_KEY environment variable is required when DEBUG is False')
else:
    FERNET_KEYS = [_fernet_key]

_allowed_hosts = os.getenv('ALLOWED_HOSTS', '')
if _allowed_hosts:
    ALLOWED_HOSTS = [h.strip() for h in _allowed_hosts.split(',') if h.strip()]
elif DEBUG:
    ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
else:
    ALLOWED_HOSTS = []

_csrf_origins = os.getenv('CSRF_TRUSTED_ORIGINS', '')
CSRF_TRUSTED_ORIGINS = [o.strip() for o in _csrf_origins.split(',') if o.strip()]

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    # Third party
    'allauth',
    'allauth.account',
    'allauth.mfa',
    'django_htmx',
    'oauth2_provider',
    # Local apps
    'apps.accounts',
    'apps.crm',
    'apps.clients',
    'apps.projects',
    'apps.tasks',
    'apps.todos',
    'apps.notes',
    'apps.salaries',
    'apps.invoices',
    'apps.leads',
    'apps.services',
    'apps.vault',
    'apps.integrations',
    'apps.imports',
    'apps.search',
    'apps.notifications',
    'apps.portal',
    'apps.mcp',
    'apps.live',
]

MIDDLEWARE = [
    'config.middleware.AlwaysHttpsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django_htmx.middleware.HtmxMiddleware',
    'apps.live.middleware.OriginTabMiddleware',
    'apps.accounts.middleware.RequireAdminTwoFactorMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'config.context_processors.version',
                'config.context_processors.theme',
                'config.context_processors.permissions',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

DATABASES = {
    'default': dj_database_url.config(
        default='postgres://postgres:postgres@localhost:5433/webftl_crm',
        # Production runs under ASGI (uvicorn), where Django opens a connection per
        # request; persistent connections are not reused there and would pile up.
        conn_max_age=0,
    )
}

# Optional. When set, live task updates (apps/live) go through Redis pub/sub
# instead of Postgres LISTEN/NOTIFY.
REDIS_URL = os.getenv('REDIS_URL', '')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = os.getenv('TIME_ZONE', 'Europe/Bucharest')
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_DIRS = [BASE_DIR / 'static']

_staticfiles_backend = (
    'django.contrib.staticfiles.storage.StaticFilesStorage'
    if DEBUG
    else 'whitenoise.storage.CompressedManifestStaticFilesStorage'
)
STORAGES = {
    # The server disk, or the S3-compatible bucket an admin sets in Settings.
    'default': {
        'BACKEND': 'apps.crm.storage.ConfiguredStorage',
    },
    'staticfiles': {
        'BACKEND': _staticfiles_backend,
    },
}

MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Auth
AUTH_USER_MODEL = 'accounts.User'
AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]
SITE_ID = 1
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/'

# Allauth
ACCOUNT_ADAPTER = 'apps.accounts.adapters.NoSignupAccountAdapter'
ACCOUNT_AUTHENTICATION_METHOD = 'email'
ACCOUNT_EMAIL_REQUIRED = True
ACCOUNT_USERNAME_REQUIRED = False
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = 'none'

# Two-factor sign-in: an authenticator app, with recovery codes as the fallback.
# Optional for everyone, required for admins (apps/accounts/middleware.py).
MFA_ADAPTER = 'apps.accounts.adapters.AgencyMFAAdapter'
MFA_SUPPORTED_TYPES = ['totp', 'recovery_codes']
MFA_TOTP_ISSUER = 'WebFTL CRM'
MFA_FORMS = {'activate_totp': 'apps.accounts.forms_mfa.StableActivateTOTPForm'}
# Also accept the code from the 30 seconds before and after, for a phone or
# server clock that is a little off.
MFA_TOTP_TOLERANCE = 1
# Set REQUIRE_ADMIN_2FA=False in the environment only to get back in after
# losing both the phone and the recovery codes; see README "Two-factor sign-in".
REQUIRE_ADMIN_2FA = env_value('REQUIRE_ADMIN_2FA', 'True') != 'False'

# Claude (MCP): this app is the OAuth server Claude signs in to (apps/mcp).
# Tokens are short, stored hashed, and bound to the /mcp endpoint; clients
# register themselves (RFC 7591): any agent with MCP_PUBLIC_REGISTRATION (the
# default), otherwise only with Claude's own or MCP_EXTRA_REDIRECT_URIS addresses.
OAUTH2_PROVIDER = {
    'SCOPES': {
        'tasks:read': 'See projects, tasks, labels and people on your projects',
        'tasks:write': 'Create and change tasks, labels, comments and subtasks',
        'time': 'Start and stop your timer and log your time',
        'leads:read': 'See leads, their labels and notes',
        'leads:write': 'Add and change leads, move them on the board, write notes',
    },
    'DEFAULT_SCOPES': ['tasks:read', 'tasks:write', 'time', 'leads:read', 'leads:write'],
    'ACCESS_TOKEN_EXPIRE_SECONDS': 60 * 60,
    'REFRESH_TOKEN_EXPIRE_SECONDS': 60 * 60 * 24 * 30,
    'AUTHORIZATION_CODE_EXPIRE_SECONDS': 60,
    'ROTATE_REFRESH_TOKEN': True,
    'REFRESH_TOKEN_REUSE_PROTECTION': True,
    'PKCE_REQUIRED': True,
    'COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT': True,
    'COMPLIANT_BCP_RFC9700_PASSWORD_GRANT': True,
    'COMPLIANT_BCP_RFC9700_PKCE_METHOD': True,
    'COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT': True,
    'COMPLIANT_BCP_RFC9700_TOKEN_STORAGE': True,
    'COMPLIANT_BCP_RFC9700_REFRESH_TOKEN': True,
    'COMPLIANT_BCP_RFC9700_PKCE_REQUIRED': True,
    'OAUTH2_RESPONSE_TYPES_SUPPORTED': ['code'],
    'OAUTH2_GRANT_TYPES_SUPPORTED': ['authorization_code', 'refresh_token'],
    'OAUTH2_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED': ['none', 'client_secret_post', 'client_secret_basic'],
    'DCR_ENABLED': True,
    # apps.mcp.oauth.RegistrationView checks redirect addresses and rate limits first.
    'DCR_REGISTRATION_PERMISSION_CLASSES': ('oauth2_provider.dcr.AllowAllDCRPermission',),
    'DCR_REGISTRATION_TOKEN_EXPIRE_SECONDS': 60 * 60 * 24 * 30,
    'OAUTH2_PROTECTED_RESOURCE_NAME': 'WebFTL CRM',
    # A token for /mcp also works on the CRM's own /api/ (the leads import).
    'RESOURCE_SERVER_TOKEN_RESOURCE_VALIDATOR': 'apps.mcp.audience.validate_resource',
    # Desktop agents that return to their own scheme (cursor://…) besides http(s).
    'ALLOWED_REDIRECT_URI_SCHEMES': ['http', 'https'] + [
        s.strip().lower() for s in env_value('MCP_REDIRECT_SCHEMES', 'cursor,vscode,vscode-insiders,windsurf').split(',')
        if s.strip()
    ],
}
# Any MCP client may register itself (True), or only Claude, loopback and MCP_EXTRA_REDIRECT_URIS (False).
MCP_PUBLIC_REGISTRATION = env_value('MCP_PUBLIC_REGISTRATION', 'True') != 'False'

# Google OAuth client for Settings > Mailboxes (Gmail API). Without them the
# Connect Google button explains what to set.
GOOGLE_OAUTH_CLIENT_ID = env_value('GOOGLE_OAUTH_CLIENT_ID')
GOOGLE_OAUTH_CLIENT_SECRET = env_value('GOOGLE_OAUTH_CLIENT_SECRET')
# Other MCP clients' callback addresses, comma-separated (Claude's are built in).
MCP_EXTRA_REDIRECT_URIS = [u.strip() for u in env_value('MCP_EXTRA_REDIRECT_URIS').split(',') if u.strip()]

# Email
# The console backend prints mail instead of sending it. That is fine in
# development, but silently swallowing password-reset mail in production is not,
# so outside DEBUG an explicit EMAIL_BACKEND is required and its absence warns.
# RESEND_API_KEY alone is enough: mail then goes out through Resend.
RESEND_API_KEY = env_value('RESEND_API_KEY')
_email_backend = env_value('EMAIL_BACKEND')
if _email_backend:
    EMAIL_BACKEND = _email_backend
elif RESEND_API_KEY:
    EMAIL_BACKEND = 'apps.crm.mail.ResendEmailBackend'
elif DEBUG:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
else:
    warnings.warn(
        'Neither RESEND_API_KEY nor EMAIL_BACKEND is set and DEBUG is False; falling back to the dummy '
        'backend. Password reset and notification mail will be discarded.',
        RuntimeWarning,
        stacklevel=2,
    )
    EMAIL_BACKEND = 'django.core.mail.backends.dummy.EmailBackend'

EMAIL_HOST = os.getenv('EMAIL_HOST', '')
EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True') == 'True'
DEFAULT_FROM_EMAIL = env_value('DEFAULT_FROM_EMAIL', 'webmaster@localhost')

# GitHub
GITHUB_WEBHOOK_SECRET = os.getenv('GITHUB_WEBHOOK_SECRET', '')

ALWAYS_HTTPS = False

# Production security headers (enabled when DEBUG is False)
if not DEBUG:
    SECURE_SSL_REDIRECT = os.getenv('SECURE_SSL_REDIRECT', 'True') == 'True'
    # Behind a TLS-terminating proxy, Django sees plain HTTP and SECURE_SSL_REDIRECT
    # would loop forever. Set this only when the proxy is trusted to set the header.
    if os.getenv('USE_X_FORWARDED_PROTO', 'False') == 'True':
        SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    # The public site is only served over https: build every absolute link with
    # https whatever the proxy forwards (config/middleware.py).
    ALWAYS_HTTPS = os.getenv('ALWAYS_HTTPS', 'False') == 'True'
    SECURE_HSTS_SECONDS = int(os.getenv('SECURE_HSTS_SECONDS', '31536000'))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_BROWSER_XSS_FILTER = True
    SECURE_CONTENT_TYPE_NOSNIFF = True

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': os.getenv('LOG_LEVEL', 'INFO'),
    },
    'loggers': {
        'django.request': {
            'handlers': ['console'],
            'level': 'WARNING',
            'propagate': False,
        },
    },
}

# Tasks closed (completed or canceled) longer ago than this leave the boards and
# the default lists. They stay in search, counts and "Show archived".
TASK_ARCHIVE_AFTER_DAYS = 14
