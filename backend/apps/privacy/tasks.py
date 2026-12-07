from celery import shared_task
from django.db import DatabaseError

from .service import due_jobs, failed, purge_step, retain


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def purge(owner):
    try:
        purge_step(owner)
    except (DatabaseError, OSError):
        failed(owner)


@shared_task(ignore_result=True)
def sweep():
    from datetime import timedelta

    from django.utils import timezone

    from apps.editorial_signals.models import Signal

    retain()
    Signal.objects.filter(
        state="closed", closed_at__lt=timezone.now() - timedelta(days=90)
    ).delete()
    for owner in due_jobs():
        purge.delay(str(owner))
