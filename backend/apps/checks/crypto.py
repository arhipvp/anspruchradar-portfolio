"""Private payloads use a dedicated keyring, never Django's signing key."""

import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder

from .limits import Unavailable


def ring():
    try:
        keys = settings.SAVED_CHECK_KEYS
        if not isinstance(keys, dict) or not keys:
            raise ValueError
        return next(iter(keys)), MultiFernet([Fernet(value.encode()) for value in keys.values()])
    except (ValueError, TypeError, AttributeError) as error:
        raise Unavailable from error


def encrypt(value):
    key, cipher = ring()
    raw = json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False, allow_nan=False).encode()
    return key, cipher.encrypt(raw).decode()


def decrypt(token):
    try:
        _, cipher = ring()
        return json.loads(cipher.decrypt(token.encode()))
    except (
        InvalidToken,
        ValueError,
        TypeError,
        UnicodeError,
        RecursionError,
        AttributeError,
    ) as error:
        raise Unavailable from error
