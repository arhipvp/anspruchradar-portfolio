import base64
import hashlib
import uuid
from datetime import timedelta

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import transaction
from django.test import Client, override_settings
from django.utils import timezone
from test_accounts_saved import account as account

from apps.checks.limits import Unavailable
from apps.editorial_signals.crypto import encrypt
from apps.editorial_signals.models import Signal
from apps.editorial_signals.service import redact
from apps.measurement.models import Consent, Erasure, Grant, Withdrawal
from apps.notifications.models import Delivery
from apps.privacy import recovery
from apps.privacy.models import RecoveryReceipt
from apps.privacy.service import close

pytestmark = pytest.mark.django_db


@pytest.fixture
def contour(tmp_path):
    key = Ed25519PrivateKey.generate()
    public = tmp_path / "public.pem"
    public.write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    with override_settings(
        RECOVERY_SOURCE_ID=str(uuid.uuid4()),
        RELEASE_SHA="a" * 40,
        RECOVERY_PUBLIC_KEY_FILE=str(public),
        RECOVERY_ISOLATED=True,
        PUBLIC_MODE=False,
        ENABLE_LOCAL_DELIVERY=False,
        DELIVERY_WAKE=False,
        ENABLE_MEASUREMENT=False,
    ):
        yield key


def proof(key, *, fenced=True):
    from django.conf import settings

    fence = {
        "nonce": str(uuid.uuid4()),
        "created_at": timezone.now().isoformat(),
        "release_sha": settings.RELEASE_SHA,
        "writers_stopped": True,
    }
    body = recovery.checkpoint(fence if fenced else None)
    snapshot = {"id": "b" * 64, "time": (timezone.now() - timedelta(hours=2)).isoformat()}
    manifest = {
        "schema_version": 1,
        "purpose": "isolated-recovery-v1",
        "checkpoint_sha256": hashlib.sha256(body.encode()).hexdigest(),
        "source_id": settings.RECOVERY_SOURCE_ID,
        "fence_id": fence["nonce"],
        "snapshot_id": snapshot["id"],
        "created_at": timezone.now().isoformat(),
    }
    manifest["signature"] = base64.b64encode(key.sign(recovery.canonical(manifest))).decode()
    return body, manifest, snapshot


def test_recovery_refuses_unproven_or_wrong_proof_and_missing_keys_without_mutation(
    account, contour
):
    args = proof(contour)
    original = account.password
    with override_settings(RECOVERY_ISOLATED=False), pytest.raises(ValueError):
        recovery.prepare(*args)
    with pytest.raises(ValueError):
        recovery.prepare(*proof(contour, fenced=False))
    body, manifest, snapshot = args
    with pytest.raises(InvalidSignature):
        recovery.prepare(body, {**manifest, "snapshot_id": "c" * 64}, snapshot)
    with override_settings(SAVED_CHECK_KEYS={}), pytest.raises(Unavailable):
        recovery.prepare(*args)
    with pytest.raises(ValueError):
        recovery.prepare(
            body, manifest, {**snapshot, "time": (timezone.now() - timedelta(days=31)).isoformat()}
        )
    account.refresh_from_db()
    assert account.password == original and not RecoveryReceipt.objects.exists()
    assert Client().get("/api/v1/preferences/").status_code == 503


def test_restore_reapplies_closure_redaction_cancels_old_sends_and_is_idempotent(account, contour):
    other = get_user_model().objects.create_user(
        "recovery-b@example.test", "Synthetic-password-123"
    )
    changed = get_user_model().objects.create_user(
        "recovery-c@example.test", "Synthetic-password-123"
    )
    old_changed = changed.password
    changed.set_password("Synthetic-new-password-456")
    changed.save()
    old_a = account.password
    close(account.pk, uuid.uuid4())
    k, blob = encrypt({"url": "https://example.test/", "description": "synthetic private report"})
    row = Signal.objects.create(
        request_key=uuid.uuid4(), fingerprint="a" * 64, key_id=k, ciphertext=blob, locale="de"
    )
    editor = get_user_model().objects.create_user(
        "recovery-editor@example.test", "Synthetic-password-123", is_staff=True, is_superuser=True
    )
    assert redact(row.pk, editor)
    args = proof(contour)
    # Simulate older restored rows after an independently fenced export.
    get_user_model().objects.filter(pk=account.pk).update(password=old_a, is_active=True)
    get_user_model().objects.filter(pk=changed.pk).update(password=old_changed)
    Signal.objects.filter(pk=row.pk).update(
        ciphertext=blob, key_id=k, fingerprint="a" * 64, state="new", closed_at=None
    )
    Session.objects.create(
        session_key="synthetic-old-session",
        session_data="",
        expire_date=timezone.now() + timedelta(days=1),
    )
    queued = Delivery.objects.create(
        owner=other, kind="auth", state="queued", message_id="synthetic-queued"
    )
    sending = Delivery.objects.create(
        owner=other, kind="auth", state="sending", message_id="synthetic-started"
    )
    result = recovery.prepare(*args)
    other.refresh_from_db()
    changed.refresh_from_db()
    row.refresh_from_db()
    queued.refresh_from_db()
    sending.refresh_from_db()
    assert not get_user_model().objects.filter(pk=account.pk).exists()
    assert other.is_active and not other.check_password("Synthetic-password-123")
    assert not changed.is_active
    assert not row.ciphertext and row.state == "closed" and not Session.objects.exists()
    assert (
        queued.state == "cancelled"
        and sending.state == "unknown"
        and sending.uncertain_retries == 1
    )
    password = other.password
    assert result["closed"] and result["requires_password_reset"]
    assert recovery.prepare(*args) == result
    other.refresh_from_db()
    assert other.password == password and other.is_active and RecoveryReceipt.objects.count() == 1


@pytest.mark.parametrize("owner_present", [True, False])
def test_account_closure_revokes_restored_grants_absent_from_withdrawal_journal(
    account, contour, owner_present
):
    owner = account.pk
    close(owner, uuid.uuid4())
    args = proof(contour)
    # An older restored grant must not survive the stronger account closure.
    consent = Consent.objects.create(owner_id=owner, allowed=True, version=1)
    grant = Grant.objects.create(consent=consent, pseudonym="f" * 64, kind="account")
    if not owner_present:
        account.delete()
    result = recovery.prepare(*args)
    consent.refresh_from_db()
    grant.refresh_from_db()
    assert not consent.allowed and grant.revoked_at is not None
    assert Erasure.objects.filter(pseudonym=grant.pseudonym).exists()
    assert Withdrawal.objects.filter(grant_id=grant.pk).count() == 1
    assert not get_user_model().objects.filter(pk=owner).exists()
    assert recovery.prepare(*args) == result
    consent.refresh_from_db()
    assert consent.version == 2
    assert Withdrawal.objects.filter(grant_id=grant.pk).count() == 1


def test_closure_restore_preserves_authoritative_withdrawal_identifier(account, contour):
    consent = Consent.objects.create(owner_id=account.pk, allowed=True, version=1)
    grant = Grant.objects.create(consent=consent, pseudonym="e" * 64, kind="account")
    before_close = transaction.savepoint()
    close(account.pk, uuid.uuid4())
    withdrawal = Withdrawal.objects.get(grant_id=grant.pk).pk
    args = proof(contour)
    transaction.savepoint_rollback(before_close)
    assert not Withdrawal.objects.exists()
    result = recovery.prepare(*args)
    grant.refresh_from_db()
    assert grant.revoked_at is not None
    assert Withdrawal.objects.get(grant_id=grant.pk).pk == withdrawal
    assert recovery.prepare(*args) == result
