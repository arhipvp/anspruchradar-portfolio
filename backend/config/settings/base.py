import json
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]
DEBUG = False
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend").split(",")
PUBLIC_ORIGIN = os.environ.get("PUBLIC_ORIGIN", "http://localhost:8080")
CSRF_TRUSTED_ORIGINS = [PUBLIC_ORIGIN]
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "rest_framework",
    "drf_spectacular",
    "allauth",
    "allauth.account",
    "allauth.headless",
    "apps.accounts",
    "apps.core",
    "apps.catalogue",
    "apps.cases",
    "apps.checks",
    "apps.notifications",
    "apps.privacy",
    "apps.editorial_signals",
    "apps.measurement",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.RequestIdMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "apps.accounts.middleware.AccountSafetyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
database = urlparse(
    os.environ.get("DATABASE_URL", "postgresql://local:local@db:5432/anspruchradar")
)
if database.scheme not in {"postgres", "postgresql"}:
    raise ImproperlyConfigured("DATABASE_URL must use PostgreSQL")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(database.path.lstrip("/")),
        "USER": unquote(database.username or ""),
        "PASSWORD": unquote(database.password or ""),
        "HOST": database.hostname,
        "PORT": database.port or 5432,
        "CONN_MAX_AGE": 0,
        "OPTIONS": {"connect_timeout": 3},
    }
}
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_ADAPTER = "apps.accounts.adapter.ClosedAccountAdapter"
ACCOUNT_PREVENT_ENUMERATION = True
ACCOUNT_EMAIL_SUBJECT_PREFIX = "[AnspruchRadar] "
ACCOUNT_EMAIL_NOTIFICATIONS = True
ACCOUNT_CHANGE_EMAIL = True
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_LOGOUT_ON_PASSWORD_CHANGE = True
LOGIN_URL = "/de/konto/anmelden/"
HEADLESS_ADAPTER = "apps.accounts.adapter.HeadlessAdapter"
HEADLESS_ONLY = True
HEADLESS_CLIENTS = ("browser",)
HEADLESS_FRONTEND_URLS = {}
SITE_ID = 1
LANGUAGE_CODE = "de"
LANGUAGES = [("de", "Deutsch"), ("en", "English")]
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
ENABLE_LOCAL_STAFF = False
PUBLIC_MODE = False
ACCOUNT_DECLARATION_VERSION = "anspruchradar-terms-2026-11-01-v2"
RELEASE_SHA = os.environ.get("RELEASE_SHA", "")
RELEASE_APPROVAL_FILE = "/run/anspruchradar/release-approved.json"
RECOVERY_ISOLATED = False
RECOVERY_SOURCE_ID = os.environ.get("RECOVERY_SOURCE_ID", "")
RECOVERY_PUBLIC_KEY_FILE = "/run/anspruchradar/recovery-public.pem"
OPERATIONS_STATE_DIR = "/run/anspruchradar"
PUBLIC_MAIL_DELIVERY = False
REAL_MAIL_RECIPIENTS = frozenset()
ENABLE_LOCAL_ACCOUNTS = False
SAVED_CHECK_KEYS = json.loads(os.environ.get("SAVED_CHECK_KEYS", "{}"))
DELIVERY_KEYS = json.loads(os.environ.get("DELIVERY_KEYS", "{}"))
ENABLE_LOCAL_DELIVERY = False
DELIVERY_WAKE = False
ENABLE_EDITORIAL_SIGNALS = False
SIGNAL_KEYS = json.loads(os.environ.get("SIGNAL_KEYS", "{}"))
JOURNAL_KEYS = json.loads(os.environ.get("JOURNAL_KEYS", "{}"))
BACKUP_MAX_AGE_DAYS = 30
# A separate release decision is required; this sprint never enables indexing.
PUBLIC_INDEXING_ENABLED = False
ENABLE_MEASUREMENT = False
ANALYTICS_SUBJECT_KEY = os.environ.get("ANALYTICS_SUBJECT_KEY", "")
ANALYTICS_URL = os.environ.get("ANALYTICS_URL", "")
ANALYTICS_HTTP_HOST = os.environ.get("ANALYTICS_HTTP_HOST", "")
ANALYTICS_PROJECT = os.environ.get("ANALYTICS_PROJECT", "anspruchradar")
ANALYTICS_INGEST_TOKEN = os.environ.get("ANALYTICS_INGEST_TOKEN", "")
ANALYTICS_SYNTHETIC = False
ANALYTICS_OUTBOX_LIMIT = 10000
AUTH_CACHE_URL = os.environ.get("AUTH_CACHE_URL", "redis://valkey:6379/3")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": AUTH_CACHE_URL,
        "KEY_PREFIX": "anspruchradar-auth-v1",
        "OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1},
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
# Staff JSON forms encode bounded definitions; public check parsers retain their own 32 KiB cap.
DATA_UPLOAD_MAX_MEMORY_SIZE = 512 * 1024
REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}
SPECTACULAR_SETTINGS = {
    "TITLE": "AnspruchRadar API",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "FlowStateEnum": ["question", "complete"],
        "ConditionStateEnum": ["true", "false", "unknown"],
        "ActionStateEnum": ["open", "closed", "unknown", "stale", "today", "expired"],
        "DeadlineStateEnum": ["future", "today", "expired", "unconfirmed"],
        "SavedStatusEnum": ["draft", "completed"],
    },
    "DESCRIPTION": (
        "Public catalogue, stateless guest discovery and case checks; "
        "closed local accounts, Radar and owner-only encrypted history. "
        "Production account routes remain closed pending G3."
    ),
}
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
EMAIL_TIMEOUT = 3
DEFAULT_FROM_EMAIL = "AnspruchRadar <noreply@example.test>"
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "redis://valkey:6379/0")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "redis://valkey:6379/1")
CHECK_RATE_LIMIT_URL = os.environ.get("CHECK_RATE_LIMIT_URL", "redis://valkey:6379/2")
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_RESULT_EXPIRES = 300
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_CONNECTION_TIMEOUT = 1
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 1, "socket_timeout": 1}
CELERY_TASK_TIME_LIMIT = 30
CELERY_TASK_SOFT_TIME_LIMIT = 20
CELERY_TIMEZONE = "Europe/Berlin"
CELERY_TASK_ROUTES = {
    "apps.notifications.tasks.send_auth": {"queue": "auth"},
    "apps.notifications.tasks.send_news": {"queue": "notifications"},
}
CELERY_BEAT_SCHEDULE = {
    "delivery-due": {"task": "apps.notifications.tasks.dispatch", "schedule": 30.0},
    "privacy-due": {"task": "apps.privacy.tasks.sweep", "schedule": 30.0},
    "measurement-due": {"task": "apps.measurement.tasks.sweep", "schedule": 30.0},
}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
