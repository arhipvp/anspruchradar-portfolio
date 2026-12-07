"""Authenticated minimal withdrawals; completeness is verified by restore control."""

import re
from datetime import timedelta
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.editorial_signals.crypto import decrypt, encrypt

from .models import Consent, Erasure, Grant, Outbox, Withdrawal


def pack():
    now = timezone.now()
    return encrypt(
        {
            "schema_version": 1,
            "kind": "analytics-withdrawals",
            "exported_at": now.isoformat(),
            "events": [
                {
                    "id": str(row.pk),
                    "owner": str(row.owner_id) if row.owner_id else None,
                    "grant": str(row.grant_id),
                    "subject": row.pseudonym,
                    "at": row.created_at.isoformat(),
                }
                for row in Withdrawal.objects.filter(
                    created_at__gte=now - timedelta(days=35)
                ).order_by("created_at", "id")
            ],
        },
        "JOURNAL_KEYS",
    )[1]


def unpack(ciphertext):
    value = decrypt(ciphertext, "JOURNAL_KEYS")
    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "kind", "exported_at", "events"}
        or value["schema_version"] != 1
        or value["kind"] != "analytics-withdrawals"
    ):
        raise ValueError("Invalid measurement journal.")
    stamp = parse_datetime(value["exported_at"])
    now = timezone.now()
    if (
        not stamp
        or timezone.is_naive(stamp)
        or stamp > now
        or now - stamp > timedelta(days=1)
        or not isinstance(value["events"], list)
    ):
        raise ValueError("A recent authenticated journal is required.")
    events = []
    for row in value["events"]:
        if (
            not isinstance(row, dict)
            or set(row) != {"id", "owner", "grant", "subject", "at"}
            or not isinstance(row["subject"], str)
            or not re.fullmatch("[a-f0-9]{64}", row["subject"])
        ):
            raise ValueError("Invalid withdrawal.")
        at = parse_datetime(row["at"])
        if not at or timezone.is_naive(at) or at > stamp or stamp - at > timedelta(days=35):
            raise ValueError("Invalid withdrawal time.")
        events.append(
            {
                "id": UUID(row["id"]),
                "owner_id": UUID(row["owner"]) if row["owner"] else None,
                "grant_id": UUID(row["grant"]),
                "pseudonym": row["subject"],
                "created_at": at,
            }
        )
    return sorted(events, key=lambda row: (row["created_at"], str(row["id"])))


@transaction.atomic
def replay(ciphertext):
    events = unpack(ciphertext)
    Outbox.objects.filter(state="pending").update(state="cancelled", failure_code="")
    for row in events:
        grant = Grant.objects.filter(pk=row["grant_id"]).first()
        if grant:
            consent = Consent.objects.select_for_update().get(pk=grant.consent_id)
            grant = Grant.objects.select_for_update().get(pk=grant.pk)
            if grant.pseudonym != row["pseudonym"] or consent.owner_id != row["owner_id"]:
                raise ValueError("Withdrawal scope mismatch.")
            Grant.objects.filter(pk=grant.pk).update(revoked_at=row["created_at"])
            if consent.allowed and not consent.grant_set.filter(revoked_at__isnull=True).exists():
                consent.allowed = False
                consent.version += 1
                consent.updated_at = row["created_at"]
                consent.save()
        Erasure.objects.update_or_create(
            pseudonym=row["pseudonym"],
            defaults={
                "state": "pending",
                "next_attempt_at": timezone.now(),
                "dispatch_after": timezone.now(),
                "completed_at": None,
                "failure_code": "",
            },
        )
        event_id = row["id"]
        values = {key: value for key, value in row.items() if key != "id"}
        old, created = Withdrawal.objects.get_or_create(pk=event_id, defaults=values)
        if not created and any(getattr(old, key) != value for key, value in values.items()):
            raise ValueError("Withdrawal identifier mismatch.")
    return len(events)
