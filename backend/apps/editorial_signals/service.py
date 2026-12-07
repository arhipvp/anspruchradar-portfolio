"""Remove unsolicited private content without reviving it during restore."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from apps.privacy.models import SYSTEM_SIGNAL_OWNER
from apps.privacy.service import record

from .models import Signal


@transaction.atomic
def redact(signal_id, actor):
    if (
        not actor.is_active
        or not actor.is_staff
        or not actor.has_perm("editorial_signals.change_signal")
    ):
        raise PermissionDenied
    row = Signal.objects.select_for_update().get(pk=signal_id)
    if not row.ciphertext:
        return False
    record(SYSTEM_SIGNAL_OWNER, "signal", row.pk)
    row.ciphertext = row.key_id = row.fingerprint = ""
    row.state = Signal.State.CLOSED
    row.closed_at = row.closed_at or timezone.now()
    row.save(update_fields=["ciphertext", "key_id", "fingerprint", "state", "closed_at"])
    return True
