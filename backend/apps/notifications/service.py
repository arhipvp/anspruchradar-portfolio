"""Durable, transactional audience and calendar decisions; no broker state is authoritative."""

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Preference, User, Watch
from apps.cases.models import ActionDeadline, Case

from . import calendar
from .models import (
    DeadlineAnnouncement,
    Delivery,
    EventReceipt,
    EventWithdrawal,
    Notification,
    ReminderPoint,
)


def company_ids(revision):
    return [str(c["id"]) for c in revision.catalogue_snapshot.get("companies", [])]


def public_case(case):
    return bool(
        case.current_revision_id
        and not case.withdrawn_at
        and hasattr(case.current_revision, "publication")
    )


def watches(owner, ids):
    return Watch.objects.filter(user_id=owner, company_id__in=ids).select_related("company")


def permissions(notification):
    rows = list(watches(notification.owner_id, notification.company_ids))
    event_ok = bool(
        notification.event_id
        and not EventWithdrawal.objects.filter(event_id=notification.event_id).exists()
    )
    reminder_ok = any(
        calendar.fresh(p.deadline, p.point, timezone.now())
        and p.expires_at > timezone.now()
        and p.deadline.action.revision_id == notification.case.current_revision_id
        for p in notification.reminderpoint_set.select_related(
            "deadline__action__revision", "deadline__source"
        )
    )
    return [row for row in rows if (event_ok and row.events) or (reminder_ok and row.reminders)]


def content(revision, *, event=None, deadline=None):
    return {
        "de": {
            "title": event.title_de if event else revision.title_de,
            "summary": event.summary_de
            if event
            else (
                "Erinnerung an eine bestätigte Frist. "
                "Prüfen Sie den aktuellen Stand und die Quelle."
            ),
        },
        "en": {
            "title": event.title_en if event else revision.title_en,
            "summary": event.summary_en
            if event
            else "Reminder about a confirmed deadline. Check the current status and source.",
        },
        "date": str(event.event_date) if event else str(calendar.day(deadline)),
        "confirmed_date": str(
            (event.confirmed_at if event else revision.reviewed_at)
            .astimezone(calendar.BERLIN)
            .date()
        ),
        "companies": revision.catalogue_snapshot.get("companies", []),
        "sources": list(revision.sources.values("url", "publisher")),
        "deadlines": [],
    }


def ensure_delivery(notification):
    from .outbox import enqueue_news

    if permissions(notification):
        enqueue_news(notification)


@transaction.atomic
def event_confirmed(event):
    revision, now = event.revision, timezone.now()
    ids = company_ids(revision)
    first = []
    for deadline in revision.actions.filter(identity__isnull=False).values_list(
        "deadlines__id", flat=True
    ):
        if not deadline:
            continue
        deadline = ActionDeadline.objects.select_related("action__revision", "source").get(
            pk=deadline
        )
        if deadline.identity and calendar.fresh(deadline, "appearance", now):
            _, created = DeadlineAnnouncement.objects.get_or_create(
                identity=deadline.identity,
                version=calendar.version(deadline),
                defaults={"event": event},
            )
            if created:
                first.append(deadline)
    audience = (
        Watch.objects.filter(company_id__in=ids, user__is_active=True)
        .values_list("user_id", flat=True)
        .order_by("user_id")
        .distinct()
    )
    for owner in audience:
        if not User.objects.select_for_update().filter(pk=owner, is_active=True).exists():
            continue
        if EventReceipt.objects.filter(owner_id=owner, event=event).exists():
            continue
        # Same-minute, not-yet-started reminder and event share one visible item/message.
        notification = (
            Notification.objects.filter(
                owner_id=owner,
                case=revision.case,
                event__isnull=True,
                deleted_at__isnull=True,
                created_at__gte=now.replace(second=0, microsecond=0),
            )
            .exclude(delivery__state__in=["sending", "accepted", "unknown", "failed"])
            .first()
        )
        if notification:
            notification.event = event
            notification.kind = "mixed"
            notification.content = content(revision, event=event)
            notification.save()
        else:
            notification = Notification.objects.create(
                owner_id=owner,
                case=revision.case,
                event=event,
                company_ids=ids,
                content=content(revision, event=event),
            )
        EventReceipt.objects.create(owner_id=owner, event=event, notification=notification)
        if watches(owner, ids).filter(reminders=True).exists():
            for deadline in first:
                ReminderPoint.objects.get_or_create(
                    owner_id=owner,
                    identity=deadline.identity,
                    version=calendar.version(deadline),
                    point="appearance",
                    defaults={
                        "case": revision.case,
                        "deadline": deadline,
                        "due_at": now,
                        "expires_at": calendar.expiry(deadline, now),
                        "state": "created",
                        "notification": notification,
                    },
                )
        ensure_delivery(notification)


@transaction.atomic
def reconcile_case(case):
    case = (
        Case.objects.select_for_update(of=("self",))
        .select_related("current_revision")
        .get(pk=case.pk)
    )
    now = timezone.now()
    # A republished snapshot is new evidence, not a new logical calendar point.
    if not public_case(case):
        cancel_case(case)
        return
    revision = case.current_revision
    owners = (
        Watch.objects.filter(
            company_id__in=company_ids(revision), reminders=True, user__is_active=True
        )
        .values_list("user_id", flat=True)
        .distinct()
    )
    # Acquire owner locks before touching points; closure and private mutations
    # use owner -> delivery/point. Materialization uses case -> owner -> point.
    owners = list(
        User.objects.select_for_update()
        .filter(pk__in=owners, is_active=True)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    for deadline in ActionDeadline.objects.filter(
        action__revision=revision,
        action__identity__isnull=False,
        identity__isnull=False,
        confirmation="confirmed",
        action__availability="open",
    ).select_related("action__revision", "source"):
        for owner in owners:
            for point, due, end in calendar.points(deadline):
                existing = ReminderPoint.objects.filter(
                    owner_id=owner,
                    identity=deadline.identity,
                    version=calendar.version(deadline),
                    point=point,
                ).first()
                if (
                    existing
                    and existing.state in {"pending", "cancelled"}
                    and not existing.notification_id
                ):
                    existing.deadline = deadline
                    if due > now or existing.state == "pending":
                        existing.state = "pending"
                        existing.save(update_fields=["deadline", "state"])
                elif not existing and due > now and end > due:
                    ReminderPoint.objects.create(
                        owner_id=owner,
                        case=case,
                        deadline=deadline,
                        identity=deadline.identity,
                        version=calendar.version(deadline),
                        point=point,
                        due_at=due,
                        expires_at=end,
                    )
    ReminderPoint.objects.filter(case=case, state="pending").exclude(
        deadline__action__revision_id=case.current_revision_id
    ).update(state="cancelled")


@transaction.atomic
def materialize_point(pk):
    # Same case lock as editorial confirmation prevents competing merged messages.
    initial = ReminderPoint.objects.filter(pk=pk).first()
    if not initial:
        return
    case = (
        Case.objects.select_for_update(of=("self",))
        .select_related("current_revision")
        .get(pk=initial.case_id)
    )
    owner = User.objects.select_for_update().filter(pk=initial.owner_id).first()
    point = (
        ReminderPoint.objects.select_for_update(of=("self",))
        .select_related("deadline__action__revision", "deadline__source")
        .filter(pk=pk)
        .first()
    )
    if not point or point.state != "pending":
        return
    now = timezone.now()
    if point.due_at > now:
        return
    if (
        not owner
        or not owner.is_active
        or not public_case(case)
        or point.deadline.action.revision_id != case.current_revision_id
        or not watches(point.owner_id, company_ids(case.current_revision))
        .filter(reminders=True)
        .exists()
    ):
        point.state = "cancelled"
    elif point.expires_at <= now:
        point.state = "skipped"
    elif not calendar.fresh(point.deadline, point.point, now):
        point.state = "blocked"
    else:
        notification = (
            Notification.objects.filter(
                owner_id=point.owner_id,
                case=case,
                deleted_at__isnull=True,
            )
            .filter(
                Q(slot_at=point.due_at.replace(second=0, microsecond=0))
                | Q(
                    event__isnull=False,
                    created_at__gte=point.due_at.replace(second=0, microsecond=0),
                    created_at__lt=point.due_at.replace(second=0, microsecond=0)
                    + timedelta(minutes=1),
                )
            )
            .exclude(delivery__state__in=["sending", "accepted", "unknown", "failed"])
            .first()
        )
        if not notification:
            notification = Notification.objects.create(
                owner_id=point.owner_id,
                case=case,
                kind="reminder",
                slot_at=point.due_at.replace(second=0, microsecond=0),
                company_ids=company_ids(case.current_revision),
                content=content(case.current_revision, deadline=point.deadline),
            )
        point.notification = notification
        point.state = "created"
        point.save()
        ensure_delivery(notification)
    point.save(update_fields=["state"])


def cancel_case(case):
    Delivery.objects.filter(
        notification__case=case, state__in=["queued", "retry", "blocked"]
    ).update(state="cancelled", ciphertext="", key_id="")
    ReminderPoint.objects.filter(case=case, state="pending").update(state="cancelled")


@transaction.atomic
def cancel_ineligible(owner):
    for delivery in (
        Delivery.objects.select_for_update(of=("self",))
        .filter(
            owner_id=owner, notification__isnull=False, state__in=["queued", "retry", "blocked"]
        )
        .select_related("notification__case")
    ):
        if not permissions(delivery.notification):
            delivery.state = "cancelled"
            delivery.ciphertext = ""
            delivery.key_id = ""
            delivery.save()
    for point in ReminderPoint.objects.filter(owner_id=owner, state="pending").select_related(
        "case__current_revision"
    ):
        if (
            not watches(owner, company_ids(point.case.current_revision))
            .filter(reminders=True)
            .exists()
        ):
            point.state = "cancelled"
            point.save(update_fields=["state"])


@transaction.atomic
def remove(notification):
    row = Notification.objects.select_for_update(of=("self",)).get(pk=notification.pk)
    from apps.privacy.service import record

    record(row.owner_id, "notification", row.pk)
    row.deleted_at = timezone.now()
    row.content = {}
    row.save(update_fields=["deleted_at", "content"])
    Delivery.objects.filter(notification=row, state__in=["queued", "retry", "blocked"]).update(
        state="cancelled", ciphertext="", key_id=""
    )


@transaction.atomic
def withdraw_event(event, actor, reason):
    from apps.cases.editorial import require_editor

    require_editor(actor)
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("Record a withdrawal reason.")
    Case.objects.select_for_update(of=("self",)).get(pk=event.revision.case_id)
    record, _ = EventWithdrawal.objects.get_or_create(
        event=event, defaults={"actor": actor, "reason": reason}
    )
    Delivery.objects.filter(
        notification__event=event, state__in=["queued", "retry", "blocked"]
    ).update(state="cancelled", ciphertext="", key_id="")
    return record


def locale_for(owner):
    return Preference.objects.filter(user_id=owner).values_list("locale", flat=True).first() or "de"
