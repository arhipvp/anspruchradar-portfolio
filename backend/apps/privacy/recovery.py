"""A closed production restore, separate from S07's synthetic replay command."""

import base64
import hashlib
import json
import secrets
from datetime import timedelta
from pathlib import Path
from uuid import UUID

from allauth.account.models import EmailAddress
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime

from apps.checks.limits import Unavailable
from apps.checks.models import SavedCheck
from apps.checks.saved_service import payload
from apps.editorial_signals.crypto import decrypt, encrypt
from apps.editorial_signals.models import Signal
from apps.measurement import journal as measurement_journal
from apps.measurement.models import Outbox
from apps.notifications.models import Delivery, ReminderPoint

from . import journal
from .models import Closure, RecoveryReceipt
from .service import purge_step, retain


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def security_state():
    """Opaque access fingerprints; credentials never leave the process."""
    values = {}
    for user in get_user_model().objects.order_by("pk").iterator():
        value = {
            "email": user.email,
            "password": user.password,
            "active": user.is_active,
            "staff": user.is_staff,
            "superuser": user.is_superuser,
            "emails": list(
                EmailAddress.objects.filter(user=user)
                .order_by("email")
                .values_list("email", "verified", "primary")
            ),
            # Keep the v1 fingerprint shape for accounts without a second factor.
            "mfa": [],
            "groups": list(user.groups.order_by("pk").values_list("pk", flat=True)),
            "permissions": list(user.user_permissions.order_by("pk").values_list("pk", flat=True)),
        }
        values[str(user.pk)] = salted_hmac(
            "recovery-access-v1", canonical(value), algorithm="sha256"
        ).hexdigest()
        if len(values) > 100000:
            raise ValueError("Recovery checkpoint exceeds its reviewed bound.")
    return values


@transaction.atomic
def checkpoint(fence=None):
    UUID(settings.RECOVERY_SOURCE_ID)
    now = timezone.now()
    if fence is not None:
        stamp = parse_datetime(fence["created_at"])
        if (
            fence.get("writers_stopped") is not True
            or not stamp
            or timezone.is_naive(stamp)
            or not now - timedelta(minutes=5) <= stamp <= now
            or fence["release_sha"] != settings.RELEASE_SHA
        ):
            raise ValueError("A current operator fence is required.")
        UUID(fence["nonce"])
    value = {
        "schema_version": 1,
        "kind": "anspruchradar-recovery",
        "source_id": settings.RECOVERY_SOURCE_ID,
        "generated_at": now.isoformat(),
        "release_sha": settings.RELEASE_SHA,
        "fenced": fence is not None,
        "fence_id": fence["nonce"] if fence else None,
        "privacy": journal.pack(),
        "measurement": measurement_journal.pack(),
        "access": security_state(),
        "key_checks": key_checks(),
    }
    return encrypt(value, "JOURNAL_KEYS")[1]


def key_checks():
    return {
        "secret": salted_hmac("recovery-secret-v1", "key-check", algorithm="sha256").hexdigest(),
        **{
            name: encrypt({"kind": "recovery-key-check", "ring": name}, name)[1]
            for name in ("SAVED_CHECK_KEYS", "SIGNAL_KEYS", "DELIVERY_KEYS")
        },
    }


def verified(ciphertext, manifest, snapshot):
    keys = {
        "schema_version",
        "purpose",
        "checkpoint_sha256",
        "source_id",
        "fence_id",
        "snapshot_id",
        "created_at",
        "signature",
    }
    if (
        set(manifest) != keys
        or manifest["schema_version"] != 1
        or manifest["purpose"] != "isolated-recovery-v1"
    ):
        raise ValueError("Invalid independent approval.")
    signature = base64.b64decode(manifest["signature"], validate=True)
    public = load_pem_public_key(Path(settings.RECOVERY_PUBLIC_KEY_FILE).read_bytes())
    public.verify(
        signature, canonical({key: value for key, value in manifest.items() if key != "signature"})
    )
    if (
        manifest["checkpoint_sha256"] != hashlib.sha256(ciphertext.encode()).hexdigest()
        or manifest["snapshot_id"] != snapshot["id"]
        or manifest["source_id"] != settings.RECOVERY_SOURCE_ID
    ):
        raise ValueError("Recovery scope mismatch.")
    now = timezone.now()
    created = parse_datetime(snapshot["time"])
    signed = parse_datetime(manifest["created_at"])
    if (
        not created
        or timezone.is_naive(created)
        or not now - timedelta(days=30) <= created <= now
        or not signed
        or timezone.is_naive(signed)
        or not now - timedelta(hours=1) <= signed <= now
    ):
        raise ValueError("A retained snapshot and fresh independent approval are required.")
    value = decrypt(ciphertext, "JOURNAL_KEYS")
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "schema_version",
            "kind",
            "source_id",
            "generated_at",
            "release_sha",
            "fenced",
            "fence_id",
            "privacy",
            "measurement",
            "access",
            "key_checks",
        }
        or value["schema_version"] != 1
        or value["kind"] != "anspruchradar-recovery"
        or value["fenced"] is not True
        or value["fence_id"] != manifest["fence_id"]
        or value["source_id"] != settings.RECOVERY_SOURCE_ID
    ):
        raise ValueError("Completeness is unproven; keep the restored application closed.")
    generated = parse_datetime(value["generated_at"])
    UUID(value["fence_id"])
    if value["release_sha"] != settings.RELEASE_SHA:
        raise ValueError("Use the exact reviewed source release for recovery.")
    if (
        not generated
        or timezone.is_naive(generated)
        or not signed - timedelta(hours=1) <= generated <= signed
        or generated < created
    ):
        raise ValueError("Invalid checkpoint chronology.")
    access = value["access"]
    if not isinstance(access, dict) or len(access) > 100000:
        raise ValueError("Invalid access checkpoint.")
    for key, digest in access.items():
        UUID(key)
        if (
            not isinstance(digest, str)
            or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
        ):
            raise ValueError("Invalid access checkpoint.")
    # Validate both inner envelopes before touching restored state.
    journal.unpack(value["privacy"])
    measurement_journal.unpack(value["measurement"])
    checks = value["key_checks"]
    if (
        not isinstance(checks, dict)
        or set(checks) != {"secret", "SAVED_CHECK_KEYS", "SIGNAL_KEYS", "DELIVERY_KEYS"}
        or checks["secret"]
        != salted_hmac("recovery-secret-v1", "key-check", algorithm="sha256").hexdigest()
    ):
        raise ValueError("The current access key is unavailable.")
    for name in ("SAVED_CHECK_KEYS", "SIGNAL_KEYS", "DELIVERY_KEYS"):
        if decrypt(checks[name], name) != {"kind": "recovery-key-check", "ring": name}:
            raise ValueError("A required data key is unavailable.")
    return value


@transaction.atomic
def prepare(ciphertext, manifest, snapshot):
    if (
        not settings.RECOVERY_ISOLATED
        or settings.PUBLIC_MODE
        or any(
            (settings.ENABLE_LOCAL_DELIVERY, settings.DELIVERY_WAKE, settings.ENABLE_MEASUREMENT)
        )
    ):
        raise ValueError("Recovery requires an explicitly closed, isolated, non-sending contour.")
    value = verified(ciphertext, manifest, snapshot)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [426731901])
    receipt = RecoveryReceipt.objects.filter(
        checkpoint_sha256=manifest["checkpoint_sha256"], snapshot_id=snapshot["id"]
    ).first()
    if receipt:
        return receipt.result
    restored = security_state()
    # Record identity differences before replay; never grant access through an old
    # email, password or role that changed after the backup.
    changed = {key for key, digest in restored.items() if value["access"].get(key) != digest}
    measurement_journal.replay(value["measurement"])
    # Restore authoritative withdrawal identifiers before account-wide closure
    # can create any additional erasure intents for older restored grants.
    journal.replay(value["privacy"])
    Delivery.objects.filter(state="sending").update(
        state="unknown", uncertain_retries=1, ciphertext="", key_id="", claim=None, lease_until=None
    )
    Delivery.objects.filter(state__in=["queued", "retry", "blocked"]).update(
        state="cancelled", ciphertext="", key_id="", claim=None, lease_until=None
    )
    ReminderPoint.objects.filter(state="pending").update(state="cancelled")
    Outbox.objects.filter(state="pending").update(state="cancelled", failure_code="")
    Session.objects.all().delete()
    for user in get_user_model().objects.select_for_update().all():
        if str(user.pk) in changed:
            user.is_active = False
        # Invalidate old reset links and passwords. Unchanged verified owners can
        # use the library reset flow at their unchanged address after reopening.
        user.set_password(secrets.token_urlsafe(48))
        user.save(update_fields=["is_active", "password"])
    for owner in list(Closure.objects.exclude(state="complete").values_list("owner_id", flat=True)):
        for _ in range(1000):
            purge_step(owner)
            if Closure.objects.get(owner_id=owner).state != "pending":
                break
    if Closure.objects.exclude(state="complete").exists():
        raise ValueError("Account cleanup is incomplete; keep recovery closed.")
    retain()
    Signal.objects.filter(
        state="closed", closed_at__lt=timezone.now() - timedelta(days=90)
    ).delete()
    # A key mismatch or corrupt record must fail the restore rather than silently
    # expose an incomplete account history as successful.
    for row in SavedCheck.objects.all().iterator():
        payload(row)
    for row in Signal.objects.exclude(ciphertext="").iterator():
        decrypt(row.ciphertext)
    result = {
        "snapshot_id": snapshot["id"],
        "checkpoint_sha256": manifest["checkpoint_sha256"],
        "closed": True,
        "requires_password_reset": True,
        "accounts_requiring_operator_review": get_user_model()
        .objects.filter(pk__in=changed)
        .count(),
    }
    RecoveryReceipt.objects.create(
        checkpoint_sha256=manifest["checkpoint_sha256"], snapshot_id=snapshot["id"], result=result
    )
    return result


ERRORS = (ValueError, KeyError, TypeError, OSError, InvalidSignature, Unavailable)
