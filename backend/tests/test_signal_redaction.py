import uuid

import pytest
from django.core.exceptions import PermissionDenied
from django.test import override_settings
from test_accounts_saved import account as account

from apps.editorial_signals.crypto import encrypt
from apps.editorial_signals.models import Signal
from apps.editorial_signals.service import redact
from apps.privacy import journal
from apps.privacy.models import SYSTEM_SIGNAL_OWNER, PrivacyEvent

pytestmark = pytest.mark.django_db


def test_only_authorized_editor_can_remove_content_even_if_the_signal_key_is_lost(account):
    user = account
    key, blob = encrypt(
        {"url": "https://example.test/", "description": "synthetic-private-content"}
    )
    row = Signal.objects.create(
        request_key=uuid.uuid4(), fingerprint="a" * 64, key_id=key, ciphertext=blob, locale="de"
    )
    with pytest.raises(PermissionDenied):
        redact(row.pk, user)
    assert not PrivacyEvent.objects.exists()
    user.is_staff = user.is_superuser = True
    user.save()
    with override_settings(SIGNAL_KEYS={}):
        assert redact(row.pk, user)
        assert not redact(row.pk, user)
    row.refresh_from_db()
    assert row.ciphertext == row.fingerprint == row.key_id == ""
    assert row.state == "closed" and row.closed_at
    event = PrivacyEvent.objects.get()
    assert (
        event.owner_id == SYSTEM_SIGNAL_OWNER
        and event.target_id == row.pk
        and event.kind == "signal"
        and not event.choices
    )
    encrypted = journal.pack()
    # Emulate an older restored row containing content removed after the backup.
    Signal.objects.filter(pk=row.pk).update(ciphertext=blob, key_id=key, fingerprint="a" * 64)
    assert journal.replay(encrypted) == 1
    assert journal.replay(encrypted) == 1
    row.refresh_from_db()
    assert row.ciphertext == row.key_id == row.fingerprint == ""
    assert PrivacyEvent.objects.count() == 1
