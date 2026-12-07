from .base import *  # noqa: F403

# Deliberately public, synthetic local value. Production cannot import this fallback.
SECRET_KEY = SECRET_KEY or "local-only-anspruchradar-not-for-production-" * 2  # noqa: F405
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.environ.get("DELIVERY_SMTP_HOST", "mailpit")  # noqa: F405
EMAIL_PORT = 1025
# Closed loopback development only; production does not mount staff or assets.
ENABLE_LOCAL_STAFF = True
ENABLE_LOCAL_ACCOUNTS = True
# Public synthetic test key only. Production imports base and has no fallback.
SAVED_CHECK_KEYS = SAVED_CHECK_KEYS or {  # noqa: F405
    "synthetic-v1": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
}
ENABLE_LOCAL_DELIVERY = True
DELIVERY_WAKE = True
DELIVERY_KEYS = DELIVERY_KEYS or {  # noqa: F405
    "synthetic-mail-v1": "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE="
}
ENABLE_EDITORIAL_SIGNALS = True
ENABLE_MEASUREMENT = True
ANALYTICS_SUBJECT_KEY = ANALYTICS_SUBJECT_KEY or "synthetic-local-measurement-only-v1"  # noqa: F405
ANALYTICS_SYNTHETIC = True
SIGNAL_KEYS = SIGNAL_KEYS or {  # noqa: F405
    "synthetic-signal-v1": "AgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgI="
}
JOURNAL_KEYS = JOURNAL_KEYS or {  # noqa: F405
    "synthetic-journal-v1": "AwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwM="
}
