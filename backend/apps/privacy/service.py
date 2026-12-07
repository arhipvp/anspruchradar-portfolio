"""Revocation and deletion are DB decisions; broker messages carry UUIDs only."""

import json
import tempfile
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import NotAuthenticated

from apps.accounts.models import Preference, Watch
from apps.checks.limits import Unavailable
from apps.checks.models import SavedCheck, SaveReceipt
from apps.checks.saved_service import Conflict, payload
from apps.notifications.models import Delivery, Notification, ReminderPoint

from .models import Closure, PrivacyEvent
from .session_cleanup import owner_ids


def active_owner(pk):
    user = get_user_model().objects.select_for_update().filter(pk=pk, is_active=True).first()
    if not user or Closure.objects.filter(owner_id=pk).exists():
        raise NotAuthenticated
    return user


def record(owner, kind, target, *, version=1, choices=None):
    return PrivacyEvent.objects.create(
        owner_id=owner, kind=kind, target_id=target, version=version, choices=choices or {}
    )


def editorial_owner(user):
    if user.is_staff or user.is_superuser:
        return True
    for relation in user._meta.related_objects:
        if relation.on_delete in {models.PROTECT, models.RESTRICT}:
            if relation.related_model._default_manager.filter(
                **{relation.field.name: user.pk}
            ).exists():
                return True
    return False


def cancel(owner):
    Delivery.objects.filter(owner_id=owner, state__in=["queued", "retry", "blocked"]).update(
        state="cancelled", ciphertext="", key_id=""
    )
    ReminderPoint.objects.filter(owner_id=owner, state="pending").update(state="cancelled")


@transaction.atomic
def close(owner, key):
    user = get_user_model().objects.select_for_update().get(pk=owner)
    existing = Closure.objects.filter(owner_id=owner).first()
    if existing:
        if existing.request_key != key:
            raise Conflict
        return existing
    if not user.is_active:
        raise NotAuthenticated
    if editorial_owner(user):
        raise Conflict(code="EDITORIAL_ACCOUNT_REQUIRES_OPERATOR")
    from apps.measurement.service import revoke_owner

    revoke_owner(owner)
    now = timezone.now()
    job = Closure.objects.create(owner_id=owner, request_key=key, due_at=now + timedelta(hours=24))
    record(owner, "account", owner)
    user.is_active = False
    # All existing Django sessions immediately fail the authentication hash check.
    user.set_unusable_password()
    user.save(update_fields=["is_active", "password"])
    cancel(owner)
    return job


@transaction.atomic
def purge_step(owner):
    job = Closure.objects.select_for_update().filter(owner_id=owner).first()
    if not job or job.state == "complete":
        return
    job.attempts += 1
    job.next_attempt_at = timezone.now() + timedelta(seconds=30)
    user = get_user_model().objects.select_for_update().filter(pk=owner).first()
    if user and editorial_owner(user):
        job.state, job.failure_code = "blocked", "EDITORIAL_HISTORY"
        job.save()
        return
    if user and user.is_active:
        job.state, job.failure_code = "blocked", "ACTIVE_ACCOUNT"
        job.save()
        return
    cancel(owner)
    # Bound each task; a killed task rolls back this batch and the sweep retries it.
    for model, field in (
        (Delivery, "owner_id"),
        (ReminderPoint, "owner_id"),
        (Notification, "owner_id"),
        (SavedCheck, "owner_id"),
        (SaveReceipt, "owner_id"),
        (Watch, "user_id"),
    ):
        ids = list(model.objects.filter(**{field: owner}).values_list("pk", flat=True)[:100])
        if ids:
            model.objects.filter(pk__in=ids).delete()
        if model.objects.filter(**{field: owner}).exists():
            job.state, job.failure_code = "pending", ""
            job.save()
            return
    # Also remove old DB sessions. Revocation does not depend on this physical cleanup.
    for session in Session.objects.all().iterator(chunk_size=100):
        if str(owner) in owner_ids(session.get_decoded()):
            session.delete()
    if user:
        user.delete()
    job.state, job.failure_code, job.completed_at = "complete", "", timezone.now()
    job.save()


def export_file(user):
    """A complete, consistent file exists before response headers can be sent."""
    from apps.measurement.service import account_permission

    output = tempfile.TemporaryFile(mode="w+b", dir="/tmp")
    encoder = json.JSONEncoder(
        default=DjangoJSONEncoder().default, ensure_ascii=False, allow_nan=False
    )
    try:
        preference = Preference.objects.filter(user=user).first()

        def write(value):
            for part in encoder.iterencode(value):
                output.write(part.encode("utf-8"))

        write(
            {
                "schema_version": 1,
                "exported_at": timezone.now(),
                "account": {
                    "id": user.pk,
                    "email": user.email,
                    "date_joined": user.date_joined,
                    "last_login": user.last_login,
                    "is_active": user.is_active,
                    "is_staff": user.is_staff,
                    "is_superuser": user.is_superuser,
                    "mfa_enabled": False,
                },
                "email_addresses": list(
                    EmailAddress.objects.filter(user=user).values("email", "verified", "primary")
                ),
                "analytics_permission": account_permission(user.pk),
                "preferences": {
                    "locale": preference.locale if preference else "de",
                    "adult_declared_at": preference.adult_declared_at if preference else None,
                    "terms_version": preference.terms_version if preference else "",
                },
                "companies": list(
                    Watch.objects.filter(user=user).values(
                        "id",
                        "company_id",
                        "events",
                        "reminders",
                        "consent_version",
                        "created_at",
                        "updated_at",
                    )
                ),
            }
        )
        output.seek(-1, 1)
        output.truncate()
        output.write(b',"saved_checks":[')
        first = True
        for row in SavedCheck.objects.filter(owner=user).order_by("id").iterator():
            historical = payload(row)
            allowed = {"schema_version", "title", "definition", "responses", "mode", "answers"}
            if (
                not allowed.issubset(historical)
                or any(
                    not isinstance(historical[field], dict)
                    for field in ("title", "definition", "responses", "answers")
                )
                or historical["mode"] not in {"check", "estimate"}
                or not historical["definition"]
            ):
                raise Unavailable
            if any(
                not isinstance(historical["title"].get(locale), str)
                or not historical["title"][locale].strip()
                or not isinstance(historical["responses"].get(locale), dict)
                or not historical["responses"][locale]
                for locale in ("de", "en")
            ):
                raise Unavailable
            if not first:
                output.write(b",")
            first = False
            write(
                {
                    "id": row.pk,
                    "flow": row.flow,
                    "case_id": row.case_id,
                    "definition_version": row.definition_version,
                    "status": row.status,
                    "record_version": row.record_version,
                    "created_at": row.created_at,
                    "updated_at": row.updated_at,
                    "historical": {field: historical[field] for field in allowed},
                }
            )
        output.write(b'],"notifications":[')
        first = True
        for row in (
            Notification.objects.filter(owner=user, deleted_at__isnull=True)
            .order_by("id")
            .iterator()
        ):
            if not first:
                output.write(b",")
            first = False
            delivery = Delivery.objects.filter(notification=row).first()
            write(
                {
                    "id": row.pk,
                    "case_id": row.case_id,
                    "event_id": row.event_id,
                    "kind": row.kind,
                    "content": row.content,
                    "read_at": row.read_at,
                    "created_at": row.created_at,
                    "email_state": delivery.state if delivery else "not_requested",
                    "possible_duplicate": bool(delivery and delivery.uncertain_retries),
                }
            )
        output.write(b'],"privacy_history":[')
        first = True
        for row in (
            PrivacyEvent.objects.filter(owner_id=user.pk).order_by("created_at", "id").iterator()
        ):
            if not first:
                output.write(b",")
            first = False
            write(
                {
                    "id": row.pk,
                    "target_id": row.target_id,
                    "kind": row.kind,
                    "version": row.version,
                    "choices": row.choices,
                    "created_at": row.created_at,
                }
            )
        output.write(b"]}")
        output.seek(0)
        return output
    except BaseException as error:
        output.close()
        if isinstance(error, (ValueError, TypeError, RecursionError)):
            raise Unavailable from error
        raise


def retain():
    from .models import RecoveryReceipt

    now = timezone.now()
    Session.objects.filter(expire_date__lt=now).delete()
    closed = {str(value) for value in Closure.objects.values_list("owner_id", flat=True)}
    if closed:
        for session in Session.objects.all().iterator(chunk_size=100):
            if owner_ids(session.get_decoded()) & closed:
                session.delete()
    terminal = Delivery.objects.filter(
        state__in=["accepted", "failed", "cancelled", "expired", "unknown"],
        updated_at__lt=now - timedelta(days=30),
    )
    terminal.filter(kind="auth").delete()
    for row in terminal.filter(kind="news").exclude(message_id__startswith="purged:"):
        # State/duplicate flag and linkage are user-visible history and dedup receipts.
        Delivery.objects.filter(pk=row.pk).update(
            attempts=0,
            message_id="purged:" + str(row.pk),
            ciphertext="",
            key_id="",
            claim=None,
            lease_until=None,
            expires_at=None,
        )
    if settings.BACKUP_MAX_AGE_DAYS > 30:
        raise ValueError("Reassess journal retention before increasing backup age.")
    PrivacyEvent.objects.filter(created_at__lt=now - timedelta(days=35)).delete()
    RecoveryReceipt.objects.filter(created_at__lt=now - timedelta(days=35)).delete()
    Closure.objects.filter(state="complete", completed_at__lt=now - timedelta(days=35)).delete()


def due_jobs():
    return Closure.objects.filter(state="pending", next_attempt_at__lte=timezone.now()).values_list(
        "owner_id", flat=True
    )[:100]


def failed(owner):
    Closure.objects.filter(owner_id=owner).exclude(state="complete").update(
        failure_code="RETRY",
        next_attempt_at=timezone.now() + timedelta(minutes=1),
        attempts=F("attempts") + 1,
    )
