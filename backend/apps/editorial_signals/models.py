import uuid

from django.db import models
from django.utils import timezone


class Signal(models.Model):
    class State(models.TextChoices):
        NEW = "new", "New"
        WORKING = "working", "In progress"
        CLOSED = "closed", "Closed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request_key = models.UUIDField(unique=True)
    fingerprint = models.CharField(max_length=64)
    key_id = models.CharField(max_length=64)
    ciphertext = models.TextField()
    locale = models.CharField(max_length=2, choices=[("de", "Deutsch"), ("en", "English")])
    state = models.CharField(max_length=12, choices=State, default=State.NEW)
    created_at = models.DateTimeField(default=timezone.now)
    closed_at = models.DateTimeField(null=True)

    def __str__(self):
        return str(self.pk)
