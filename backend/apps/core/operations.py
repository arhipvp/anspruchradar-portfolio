"""A generic external alarm target; operational details stay in private files/admin."""

import base64
import json
from datetime import timedelta
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.measurement.models import Erasure, Outbox
from apps.privacy.models import Closure
from apps.privacy.recovery import canonical


def recent(value, age):
    stamp = parse_datetime(value) if isinstance(value, str) else None
    return bool(
        stamp and timezone.is_aware(stamp) and timezone.now() - age <= stamp <= timezone.now()
    )


def healthy():
    if not settings.PUBLIC_MODE:
        return True
    try:
        root = Path(settings.OPERATIONS_STATE_DIR)
        backup = json.loads((root / "backup-status.json").read_text())
        checkpoint = json.loads((root / "checkpoint-status.json").read_text())
        retention = json.loads((root / "retention-status.json").read_text())
        offsite = json.loads((root / "offsite-status.json").read_text())
        public = load_pem_public_key(Path(settings.RECOVERY_PUBLIC_KEY_FILE).read_bytes())
        signature = base64.b64decode(offsite["signature"], validate=True)
        public.verify(
            signature,
            canonical({key: value for key, value in offsite.items() if key != "signature"}),
        )
        if (
            backup.get("failure_code")
            or backup.get("source_id") != settings.RECOVERY_SOURCE_ID
            or retention.get("failure_code")
            or not recent(retention.get("last_successful_at"), timedelta(hours=24))
            or not recent(backup.get("last_successful_at"), timedelta(hours=24))
            or checkpoint.get("failure_code")
            or not recent(checkpoint.get("exported_at"), timedelta(minutes=15))
            or not recent(offsite.get("copied_at"), timedelta(hours=24))
            or not recent(offsite.get("snapshot_time"), timedelta(hours=24))
            or offsite.get("kind") != "anspruchradar-offsite-copy"
            or offsite.get("source_id") != settings.RECOVERY_SOURCE_ID
        ):
            return False
    except (OSError, ValueError, TypeError, KeyError, InvalidSignature):
        return False
    now = timezone.now()
    return not (
        Closure.objects.exclude(state="complete").filter(due_at__lt=now).exists()
        or Erasure.objects.filter(
            state="pending", requested_at__lt=now - timedelta(minutes=30)
        ).exists()
        or Outbox.objects.filter(state="pending", occurred_at__lt=now - timedelta(hours=1)).exists()
    )
