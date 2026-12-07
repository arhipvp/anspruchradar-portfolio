"""Encrypted exchange for isolated replay. Independent backup freshness is a S09 gate."""

from datetime import timedelta
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import Watch
from apps.checks.models import SavedCheck
from apps.checks.saved_service import Conflict
from apps.editorial_signals.crypto import decrypt, encrypt
from apps.editorial_signals.models import Signal
from apps.notifications.models import Notification

from .models import SYSTEM_SIGNAL_OWNER, Closure, PrivacyEvent
from .service import cancel, editorial_owner


def pack():
    now = timezone.now()
    return encrypt(
        {
            "schema_version": 1,
            "exported_at": now.isoformat(),
            "events": [
                {
                    "id": str(row.pk),
                    "owner": str(row.owner_id),
                    "target": str(row.target_id),
                    "kind": row.kind,
                    "version": row.version,
                    "choices": row.choices,
                    "at": row.created_at.isoformat(),
                }
                for row in PrivacyEvent.objects.filter(
                    created_at__gte=now - timedelta(days=35)
                ).order_by("created_at", "id")
            ],
        },
        "JOURNAL_KEYS",
    )[1]


def unpack(ciphertext):
    value = decrypt(ciphertext, "JOURNAL_KEYS")
    now = timezone.now()
    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "exported_at", "events"}
        or value["schema_version"] != 1
    ):
        raise ValueError("Unsupported journal.")
    stamp = parse_datetime(value["exported_at"])
    if not stamp or timezone.is_naive(stamp) or stamp > now or now - stamp > timedelta(days=1):
        raise ValueError(
            "A recent journal export is required; this does not prove external completeness."
        )
    events = value["events"]
    if not isinstance(events, list):
        raise ValueError("Invalid journal.")
    validated = []
    for event in events:
        if not isinstance(event, dict) or set(event) != {
            "id",
            "owner",
            "target",
            "kind",
            "version",
            "choices",
            "at",
        }:
            raise ValueError("Invalid event.")
        at = parse_datetime(event["at"])
        choices = event["choices"]
        if (
            event["kind"] not in {"account", "saved", "watch", "notification", "consent", "signal"}
            or (event["kind"] == "signal" and event["owner"] != str(SYSTEM_SIGNAL_OWNER))
            or type(event["version"]) is not int
            or event["version"] < 1
            or not at
            or timezone.is_naive(at)
            or at > stamp
            or stamp - at > timedelta(days=35)
            or not isinstance(choices, dict)
            or (
                event["kind"] == "consent"
                and (
                    set(choices) != {"events", "reminders"}
                    or any(type(v) is not bool for v in choices.values())
                )
            )
            or (event["kind"] != "consent" and choices)
        ):
            raise ValueError("Invalid event.")
        validated.append(
            {
                **event,
                "id": UUID(event["id"]),
                "owner": UUID(event["owner"]),
                "target": UUID(event["target"]),
                "at": at,
            }
        )
    return sorted(validated, key=lambda row: (row["at"], str(row["id"])))


@transaction.atomic
def apply_event(event):
    owner, target, kind = event["owner"], event["target"], event["kind"]
    user = (
        None
        if kind == "signal"
        else get_user_model().objects.select_for_update().filter(pk=owner).first()
    )
    if kind == "account":
        from apps.measurement.service import revoke_owner

        # Closure overrides older restored permissions even when their grants
        # are absent from the separate withdrawal journal.
        revoke_owner(owner)
    if kind == "account" and user:
        if editorial_owner(user):
            raise Conflict(code="EDITORIAL_ACCOUNT_REQUIRES_OPERATOR")
        user.is_active = False
        user.set_unusable_password()
        user.save(update_fields=["is_active", "password"])
        Closure.objects.update_or_create(
            owner_id=owner,
            defaults={
                "request_key": event["id"],
                "state": "pending",
                "requested_at": event["at"],
                "due_at": event["at"] + timedelta(hours=24),
                "next_attempt_at": timezone.now(),
                "completed_at": None,
                "failure_code": "",
            },
        )
    elif kind == "saved":
        SavedCheck.objects.filter(owner_id=owner, pk=target).delete()
    elif kind == "watch":
        Watch.objects.filter(user_id=owner, pk=target).delete()
    elif kind == "notification":
        Notification.objects.filter(owner_id=owner, pk=target).update(
            deleted_at=event["at"], content={}
        )
    elif kind == "consent":
        Watch.objects.filter(
            user_id=owner, pk=target, consent_version__lte=event["version"]
        ).update(consent_version=event["version"], **event["choices"])
    elif kind == "signal":
        Signal.objects.filter(pk=target).update(
            ciphertext="", key_id="", fingerprint="", state="closed", closed_at=event["at"]
        )
    if kind != "signal":
        cancel(owner)
    from apps.notifications.service import cancel_ineligible

    if user:
        cancel_ineligible(owner)
    values = {
        "owner_id": owner,
        "target_id": target,
        "kind": kind,
        "version": event["version"],
        "choices": event["choices"],
        "created_at": event["at"],
    }
    old, created = PrivacyEvent.objects.get_or_create(pk=event["id"], defaults=values)
    if not created and any(getattr(old, key) != value for key, value in values.items()):
        raise ValueError("Journal identifier mismatch.")


def replay(ciphertext):
    events = unpack(ciphertext)
    # No restored queued message is evidence of a send that is still authorized.
    from apps.notifications.models import Delivery, ReminderPoint

    Delivery.objects.filter(state__in=["queued", "retry", "blocked"]).update(
        state="cancelled", ciphertext="", key_id=""
    )
    ReminderPoint.objects.filter(state="pending").update(state="cancelled")
    for event in events:
        apply_event(event)
    return len(events)
