import uuid

from django.db import models
from django.utils import timezone


class Consent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # No User FK: the minimal revocation intent must survive account cleanup.
    owner_id = models.UUIDField(null=True, unique=True)
    browser_key = models.CharField(max_length=64, null=True, blank=True, unique=True)
    allowed = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(owner_id__isnull=False, browser_key__isnull=True)
                    | models.Q(owner_id__isnull=True, browser_key__isnull=False)
                ),
                name="measurement_consent_scope",
            )
        ]

    def __str__(self):
        return str(self.pk)


class Grant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    consent = models.ForeignKey(Consent, on_delete=models.CASCADE)
    pseudonym = models.CharField(max_length=64, unique=True)
    kind = models.CharField(max_length=7, choices=[("account", "Account"), ("browser", "Browser")])
    notice_version = models.CharField(max_length=64, default="", blank=True)
    adult_declared = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    def __str__(self):
        return str(self.pk)


class Outbox(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grant = models.ForeignKey(Grant, on_delete=models.CASCADE)
    client_event_id = models.UUIDField()
    event_id = models.UUIDField(unique=True)
    flow_id = models.UUIDField()
    name = models.CharField(max_length=20)
    scenario = models.CharField(max_length=20)
    locale = models.CharField(max_length=2)
    occurred_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    synthetic = models.BooleanField(default=False)
    state = models.CharField(max_length=12, default="pending", db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    dispatch_after = models.DateTimeField(default=timezone.now, db_index=True)
    failure_code = models.CharField(max_length=24, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["grant", "client_event_id"], name="measurement_event_once"
            )
        ]

    def __str__(self):
        return str(self.pk)


class Erasure(models.Model):
    # A receiver pseudonym is not a credential; this row contains no email/answers.
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pseudonym = models.CharField(max_length=64, unique=True)
    requested_at = models.DateTimeField(default=timezone.now)
    state = models.CharField(max_length=12, default="pending", db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    dispatch_after = models.DateTimeField(default=timezone.now, db_index=True)
    completed_at = models.DateTimeField(null=True)
    failure_code = models.CharField(max_length=24, blank=True)

    def __str__(self):
        return str(self.pk)


class Withdrawal(models.Model):
    """Minimal append-only input for independent revocation-journal replay."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner_id = models.UUIDField(null=True)
    grant_id = models.UUIDField(unique=True)
    pseudonym = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    def __str__(self):
        return str(self.pk)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            from django.core.exceptions import ValidationError

            raise ValidationError("Withdrawals are append-only.")
        return super().save(*args, **kwargs)


class QueueLock(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)

    def __str__(self):
        return str(self.pk)
