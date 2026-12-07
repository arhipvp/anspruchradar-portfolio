from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError

from .models import Erasure, Outbox
from .service import deliver, erase, expire


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def send(pk):
    if settings.ENABLE_MEASUREMENT:
        deliver(pk)


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def remove(pk):
    erase(pk)


@shared_task(ignore_result=True)
def sweep():
    expire()
    now = timezone.now()
    if not publish_due(Erasure, remove, now):
        return
    if not settings.ENABLE_MEASUREMENT:
        return
    publish_due(Outbox, send, now)


def publish_due(model, task, now):
    # A bounded publication lease prevents each sweep from multiplying queued
    # copies while a receiver is slow. Expired broker messages are replaced from
    # the DB; broker loss can delay a job but cannot remove the durable intent.
    with transaction.atomic():
        ids = list(
            model.objects.select_for_update(skip_locked=True)
            .filter(
                state="pending",
                next_attempt_at__lte=now,
                dispatch_after__lte=now,
            )
            .order_by("next_attempt_at", "id")
            .values_list("pk", flat=True)[:100]
        )
        model.objects.filter(pk__in=ids).update(dispatch_after=now + timedelta(minutes=5))
    for pk in ids:
        try:
            task.apply_async(args=[str(pk)], expires=300, retry=False)
        except (OperationalError, RedisError, OSError):
            return False
    return True
