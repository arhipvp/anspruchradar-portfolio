"""Mail payload keys are separate from sessions and SavedCheck keys."""

import json

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

from apps.checks.limits import Unavailable


def ring():
    try:
        keys = settings.DELIVERY_KEYS
        if not isinstance(keys, dict) or not keys:
            raise ValueError
        return next(iter(keys)), MultiFernet([Fernet(value.encode()) for value in keys.values()])
    except (ValueError, TypeError, AttributeError) as error:
        raise Unavailable from error


def encrypt(value):
    key, cipher = ring()
    return key, cipher.encrypt(
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
    ).decode()


def decrypt(value):
    try:
        return json.loads(ring()[1].decrypt(value.encode()))
    except (InvalidToken, ValueError, TypeError, AttributeError, UnicodeError) as error:
        raise Unavailable from error
