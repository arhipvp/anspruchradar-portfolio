import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.cases.models import ImmutableRecord


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT)
    event = models.ForeignKey("cases.CaseEvent", null=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, default="event")
    content = models.JSONField(default=dict)
    company_ids = models.JSONField(default=list)
    read_at = models.DateTimeField(null=True)
    deleted_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(default=timezone.now)
    slot_at = models.DateTimeField(null=True)

    def __str__(self):
        return str(self.pk)


class EventReceipt(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    event = models.ForeignKey("cases.CaseEvent", on_delete=models.PROTECT)
    notification = models.ForeignKey(Notification, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "event"], name="notice_event_owner")
        ]

    def __str__(self):
        return str(self.pk)


class EventWithdrawal(ImmutableRecord):
    event = models.OneToOneField("cases.CaseEvent", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.TextField(max_length=2000)

    def __str__(self):
        return str(self.pk)


class DeadlineAnnouncement(models.Model):
    identity = models.UUIDField()
    version = models.CharField(max_length=64)
    event = models.ForeignKey("cases.CaseEvent", on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["identity", "version"], name="deadline_first_announcement"
            )
        ]

    def __str__(self):
        return str(self.pk)


class ReminderPoint(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    case = models.ForeignKey("cases.Case", on_delete=models.PROTECT)
    deadline = models.ForeignKey("cases.ActionDeadline", on_delete=models.PROTECT)
    identity = models.UUIDField()
    version = models.CharField(max_length=64)
    point = models.CharField(max_length=16)
    due_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    state = models.CharField(max_length=16, default="pending")
    notification = models.ForeignKey(Notification, null=True, on_delete=models.SET_NULL)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "identity", "version", "point"], name="reminder_logical_point"
            )
        ]
        indexes = [models.Index(fields=["state", "due_at"])]

    def __str__(self):
        return str(self.pk)


class Delivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.OneToOneField(Notification, null=True, on_delete=models.CASCADE)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    kind = models.CharField(max_length=16)
    state = models.CharField(max_length=16, default="queued")
    attempts = models.PositiveSmallIntegerField(default=0)
    uncertain_retries = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    claim = models.UUIDField(null=True)
    key_id = models.CharField(max_length=64, blank=True)
    ciphertext = models.TextField(blank=True)
    message_id = models.CharField(max_length=160, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_attempt_at"])]

    def __str__(self):
        return str(self.pk)
