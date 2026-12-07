import os
from email.utils import parseaddr
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import ANALYTICS_INGEST_TOKEN, ANALYTICS_SUBJECT_KEY, ANALYTICS_URL

if len(SECRET_KEY) < 50 or SECRET_KEY.startswith("local-"):  # noqa: F405
    raise ImproperlyConfigured("A separate production secret key is required")
if not all(
    os.environ.get(name) for name in ("DATABASE_URL", "PUBLIC_ORIGIN", "DJANGO_ALLOWED_HOSTS")
):
    raise ImproperlyConfigured("Explicit production database, origin and hosts are required")
origin = urlparse(PUBLIC_ORIGIN)  # noqa: F405
if (
    origin.scheme != "https"
    or not origin.hostname
    or origin.username
    or origin.password
    or origin.query
    or origin.fragment
    or origin.path not in {"", "/"}
):
    raise ImproperlyConfigured("PUBLIC_ORIGIN must be HTTPS")
if "*" in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured("Wildcard hosts are not allowed")
if origin.hostname not in ALLOWED_HOSTS:  # noqa: F405
    raise ImproperlyConfigured("The canonical host must be explicitly allowed")
SECURE_SSL_REDIRECT = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_HOST = origin.netloc
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
STATIC_ROOT = "/app/staticfiles"


def flag(name):
    value = os.environ.get(name, "0")
    if value not in {"0", "1"}:
        raise ImproperlyConfigured(f"{name} must be 0 or 1")
    return value == "1"


PUBLIC_MODE = flag("PUBLIC_MODE")
RECOVERY_ISOLATED = flag("RECOVERY_ISOLATED")
# Retain the existing internal flag names for S01–S07 compatibility. Their
# production values are explicit and never inherit the synthetic local setup.
ENABLE_LOCAL_STAFF = flag("STAFF_ENABLED")
ENABLE_LOCAL_ACCOUNTS = flag("ACCOUNTS_ENABLED")
ENABLE_LOCAL_DELIVERY = flag("DELIVERY_ENABLED")
ENABLE_EDITORIAL_SIGNALS = flag("SIGNALS_ENABLED")
ENABLE_MEASUREMENT = flag("ANALYTICS_ENABLED")
PUBLIC_INDEXING_ENABLED = flag("PUBLIC_INDEXING_ENABLED")
PUBLIC_MAIL_DELIVERY = flag("PUBLIC_MAIL_DELIVERY")
DELIVERY_WAKE = ENABLE_LOCAL_DELIVERY
if not PUBLIC_MODE and any(
    (
        ENABLE_LOCAL_STAFF,
        ENABLE_LOCAL_ACCOUNTS,
        ENABLE_LOCAL_DELIVERY,
        ENABLE_EDITORIAL_SIGNALS,
        ENABLE_MEASUREMENT,
        PUBLIC_INDEXING_ENABLED,
        PUBLIC_MAIL_DELIVERY,
    )
):
    raise ImproperlyConfigured("Production features require explicit PUBLIC_MODE")
if ENABLE_LOCAL_ACCOUNTS and not ENABLE_LOCAL_DELIVERY:
    raise ImproperlyConfigured("Accounts require an accepted mail transport")
for name, needed in (
    ("SAVED_CHECK_KEYS", ENABLE_LOCAL_ACCOUNTS),
    ("DELIVERY_KEYS", ENABLE_LOCAL_DELIVERY),
    ("SIGNAL_KEYS", ENABLE_EDITORIAL_SIGNALS),
    ("JOURNAL_KEYS", ENABLE_LOCAL_ACCOUNTS or ENABLE_MEASUREMENT),
):
    if needed:
        try:
            keys = globals()[name]
            if not isinstance(keys, dict) or not keys:
                raise ValueError
            for key, value in keys.items():
                if not isinstance(key, str) or not key or len(key) > 40:
                    raise ValueError
                Fernet(value.encode())
        except (ValueError, TypeError, AttributeError):
            raise ImproperlyConfigured(f"A separate valid {name} keyring is required") from None
if ENABLE_MEASUREMENT and (
    len(ANALYTICS_SUBJECT_KEY) < 32 or not ANALYTICS_INGEST_TOKEN or not ANALYTICS_URL
):
    raise ImproperlyConfigured("Separate analytics configuration is required")
if ENABLE_LOCAL_DELIVERY:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    # Authenticated submission can wait for the server's content filters.
    # Keep this bounded below the mail task's 20-second soft limit.
    EMAIL_TIMEOUT = 10
    EMAIL_HOST = os.environ.get("SMTP_HOST", "")
    EMAIL_PORT = 587
    EMAIL_USE_TLS = True
    EMAIL_USE_SSL = False
    EMAIL_HOST_USER = os.environ.get("SMTP_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
    REAL_MAIL_RECIPIENTS = frozenset(
        x.strip().lower()
        for x in os.environ.get("REAL_MAIL_RECIPIENTS", "").split(",")
        if x.strip()
    )
    if not all(
        (EMAIL_HOST, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD, DEFAULT_FROM_EMAIL)
    ) or EMAIL_HOST in {"mailpit", "smtp-fault"}:
        raise ImproperlyConfigured("Separate authenticated STARTTLS mail configuration is required")
    if parseaddr(DEFAULT_FROM_EMAIL)[1].lower() != EMAIL_HOST_USER.lower():
        raise ImproperlyConfigured("SMTP identity must match the sender")
    if not PUBLIC_MAIL_DELIVERY and not REAL_MAIL_RECIPIENTS:
        raise ImproperlyConfigured(
            "Closed SMTP acceptance requires an explicit recipient allowlist"
        )
