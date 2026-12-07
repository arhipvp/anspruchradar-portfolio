from .local import *  # noqa: F403

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "backend", "testserver"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
DELIVERY_WAKE = False
