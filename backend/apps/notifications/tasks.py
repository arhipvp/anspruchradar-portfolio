from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .models import Delivery, ReminderPoint
from .outbox import attempt, recover_leases


@shared_task(ignore_result=True)
def dispatch():
    if not settings.ENABLE_LOCAL_DELIVERY:
        return
    from apps.cases.models import Case

    from .service import materialize_point, reconcile_case

    recover_leases()
    for case in (
        Case.objects.filter(current_revision__isnull=False)
        .select_related("current_revision")
        .iterator()
    ):
        reconcile_case(case)
    for pk in ReminderPoint.objects.filter(state="pending", due_at__lte=timezone.now()).values_list(
        "pk", flat=True
    )[:200]:
        materialize_point(pk)
    for row in Delivery.objects.filter(
        state__in=["queued", "retry", "blocked"], next_attempt_at__lte=timezone.now()
    ).order_by("next_attempt_at", "id")[:200]:
        task = send_auth if row.kind == "auth" else send_news
        # Broker loss does not destroy the DB intent. The next sweep republishes it.
        task.delay(str(row.pk))


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def send_auth(pk):
    attempt(pk)


@shared_task(ignore_result=True, acks_late=True, reject_on_worker_lost=True)
def send_news(pk):
    attempt(pk)
