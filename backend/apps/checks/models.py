import uuid

from django.conf import settings
from django.db import models

from apps.cases.models import ImmutableRecord


class DiscoveryRevision(ImmutableRecord):
    number = models.PositiveIntegerField(unique=True)
    definition = models.JSONField()


class DiscoveryPublication(ImmutableRecord):
    revision = models.OneToOneField(
        DiscoveryRevision, on_delete=models.PROTECT, related_name="publication"
    )
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.TextField(max_length=2000)
    fingerprint = models.CharField(max_length=64)


class DiscoveryDraft(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    definition = models.JSONField(default=dict, blank=True)
    current_revision = models.ForeignKey(
        DiscoveryRevision, null=True, blank=True, on_delete=models.PROTECT, editable=False
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="discovery_singleton")]
        permissions = [("publish_discovery", "Confirm publication of discovery definitions")]

    def __str__(self):
        return "Discovery DE/EN"


class SavedCheck(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    flow = models.CharField(max_length=12, choices=[("case", "case"), ("discovery", "discovery")])
    case_id = models.UUIDField(null=True, blank=True)
    definition_version = models.CharField(max_length=64)
    status = models.CharField(
        max_length=12, choices=[("draft", "draft"), ("completed", "completed")]
    )
    record_version = models.PositiveIntegerField(default=1)
    payload_version = models.PositiveSmallIntegerField(default=1)
    key_id = models.CharField(max_length=48)
    ciphertext = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(flow="case", case_id__isnull=False)
                | models.Q(flow="discovery", case_id__isnull=True),
                name="saved_flow_case",
            )
        ]

    def __str__(self):
        return str(self.pk)


class SaveReceipt(models.Model):
    """Minimal encrypted intent and tombstone: a late retry cannot resurrect deletion."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.UUIDField()
    saved = models.ForeignKey(SavedCheck, on_delete=models.SET_NULL, null=True)
    key_id = models.CharField(max_length=48)
    ciphertext = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "key"], name="save_owner_request")]

    def __str__(self):
        return str(self.pk)
