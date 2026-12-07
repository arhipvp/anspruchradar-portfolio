import uuid

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

SYSTEM_SIGNAL_OWNER = uuid.UUID(int=0)


class RecoveryReceipt(models.Model):
    checkpoint_sha256 = models.CharField(max_length=64)
    snapshot_id = models.CharField(max_length=64)
    result = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["checkpoint_sha256", "snapshot_id"], name="recovery_preparation_once"
            )
        ]

    def __str__(self):
        return self.checkpoint_sha256


class PrivacyEvent(models.Model):
    """Minimal restore instructions, independent of the lifetime of a User row."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner_id = models.UUIDField(db_index=True)
    target_id = models.UUIDField()
    kind = models.CharField(max_length=20)
    version = models.PositiveIntegerField(default=1)
    choices = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        return str(self.pk)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Privacy events are append-only.")
        return super().save(*args, **kwargs)


class Closure(models.Model):
    owner_id = models.UUIDField(primary_key=True)
    request_key = models.UUIDField()
    state = models.CharField(max_length=16, default="pending")
    requested_at = models.DateTimeField(default=timezone.now)
    due_at = models.DateTimeField()
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    completed_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    failure_code = models.CharField(max_length=32, blank=True)

    def __str__(self):
        return str(self.pk)
