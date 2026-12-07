import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

from apps.checks.limits import Unavailable


def ring(name="SIGNAL_KEYS"):
    try:
        keys = getattr(settings, name)
        if not isinstance(keys, dict) or not keys:
            raise ValueError
        return next(iter(keys)), MultiFernet([Fernet(value.encode()) for value in keys.values()])
    except (ValueError, TypeError, AttributeError) as error:
        raise Unavailable from error


def encrypt(value, name="SIGNAL_KEYS"):
    key, cipher = ring(name)
    return key, cipher.encrypt(
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    ).decode()


def decrypt(value, name="SIGNAL_KEYS"):
    try:
        return json.loads(ring(name)[1].decrypt(value.encode()))
    except (ValueError, TypeError, AttributeError, InvalidToken, UnicodeError) as error:
        raise Unavailable from error
