"""Bounded SMTP attempts with an explicit unknown outcome and durable recovery."""

import hashlib
import smtplib
import uuid
from datetime import timedelta
from email.utils import make_msgid
from urllib.parse import urlsplit

from allauth.account import app_settings
from allauth.account.models import EmailAddress, get_emailconfirmation_model
from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import transaction
from django.utils import timezone
from kombu.exceptions import OperationalError
from redis.exceptions import RedisError

from apps.accounts.models import User
from apps.checks.limits import Unavailable

from .crypto import decrypt, encrypt
from .models import Delivery, EventWithdrawal, Notification

TERMINAL = {"accepted", "failed", "cancelled", "expired", "unknown"}


def wake(row):
    if not settings.DELIVERY_WAKE:
        return
    pk, kind = str(row.pk), row.kind

    def publish():
        from .tasks import send_auth, send_news

        try:
            (send_auth if kind == "auth" else send_news).apply_async(args=[pk], retry=False)
        except (OperationalError, RedisError, OSError):
            pass  # The committed intent is retried by the periodic DB sweep.

    transaction.on_commit(publish)


def pack(message):
    return {
        "subject": message.subject,
        "body": message.body,
        "from": message.from_email,
        "to": message.to,
        "alternatives": [list(a) for a in getattr(message, "alternatives", [])],
    }


def safe_target(email):
    if not settings.ENABLE_LOCAL_DELIVERY:
        return False
    if not settings.PUBLIC_MODE:
        return email.lower().endswith(".test")
    domain = email.rsplit("@", 1)[-1].lower()
    if (
        domain in {"example.com", "example.net", "example.org"}
        or "." not in domain
        or domain.endswith((".test", ".invalid", ".example", ".localhost"))
    ):
        return False
    return settings.PUBLIC_MAIL_DELIVERY or email.lower() in settings.REAL_MAIL_RECIPIENTS


def new_message_id():
    return make_msgid(
        domain=urlsplit(settings.PUBLIC_ORIGIN).hostname
        if settings.PUBLIC_MODE
        else "anspruchradar.test"
    )


def enqueue_auth(message, template, context):
    if len(message.to) != 1 or not safe_target(message.to[0]):
        raise Unavailable
    user = context.get("user")
    payload = pack(message)
    payload.update(purpose=template, user=str(user.pk) if user else None)
    if "password_reset_key" in template or "email_confirmation" in template:
        payload["token"] = context.get("key")
        if not payload["token"]:
            raise Unavailable
    if user and "password_reset_key" in template:
        payload["password_stamp"] = hashlib.sha256(user.password.encode()).hexdigest()
    lifetime = (
        settings.PASSWORD_RESET_TIMEOUT
        if "password_reset_key" in template
        else app_settings.EMAIL_CONFIRMATION_EXPIRE_DAYS * 86400
        if "email_confirmation" in template
        else 86400
    )
    key, ciphertext = encrypt(payload)
    row = Delivery.objects.create(
        owner=user,
        kind="auth",
        key_id=key,
        ciphertext=ciphertext,
        expires_at=timezone.now() + timedelta(seconds=lifetime),
        message_id=new_message_id(),
    )
    wake(row)
    return row


def enqueue_news(notification):
    email = EmailAddress.objects.filter(
        user_id=notification.owner_id, primary=True, verified=True
    ).first()
    if not email or not safe_target(email.email):
        return
    # The recipient and current links are rebuilt immediately before SMTP.
    key, ciphertext = encrypt({"notification": str(notification.pk)})
    row, created = Delivery.objects.get_or_create(
        notification=notification,
        defaults={
            "owner_id": notification.owner_id,
            "kind": "news",
            "key_id": key,
            "ciphertext": ciphertext,
            "message_id": new_message_id(),
        },
    )
    if created:
        wake(row)


def news_message(notification):
    from .service import locale_for, permissions, public_case
    from .unsubscribe import make_token

    if notification.deleted_at or not public_case(notification.case):
        return None
    if not User.objects.filter(pk=notification.owner_id, is_active=True).exists():
        return None
    allowed = permissions(notification)
    if not allowed:
        return None
    email = EmailAddress.objects.filter(
        user_id=notification.owner_id, primary=True, verified=True
    ).first()
    if not email or not safe_target(email.email):
        return None
    locale = locale_for(notification.owner_id)
    content = notification.content[locale]
    leaf = "faelle" if locale == "de" else "cases"
    slug = getattr(notification.case, "slug_" + locale)
    path = f"/{locale}/{leaf}/{slug}/"
    if (
        notification.event_id
        and not EventWithdrawal.objects.filter(event_id=notification.event_id).exists()
    ):
        path += f"#event-{notification.event_id}"
    token = make_token(notification, allowed, email.email)
    unsubscribe = (
        "/de/benachrichtigungen/abbestellen/"
        if locale == "de"
        else "/en/notifications/unsubscribe/"
    )
    origin = settings.PUBLIC_ORIGIN.rstrip("/")
    body = (
        content["summary"]
        + "\n\n"
        + ("Bestätigter Stand: " if locale == "de" else "Confirmed on: ")
        + notification.content["confirmed_date"]
        + "\n"
    )
    body += (
        "\n".join(c["name"] for c in notification.content.get("companies", []))
        + "\n\n"
        + origin
        + path
    )
    for point in notification.reminderpoint_set.select_related("deadline__action"):
        from .calendar import fresh

        if (
            point.deadline.action.revision_id != notification.case.current_revision_id
            or point.expires_at <= timezone.now()
            or not fresh(point.deadline, point.point, timezone.now())
        ):
            continue
        body += (
            "\n"
            + ("Frist laut Quelle: " if locale == "de" else "Deadline according to source: ")
            + str(point.deadline.date or point.deadline.instant)
        )
    body += (
        "\n\n"
        + ("Quellen:\n" if locale == "de" else "Sources:\n")
        + "\n".join(s["url"] for s in notification.content.get("sources", []))
    )
    body += "\n\n" + (
        "Aktuellen Stand und Bedingungen prüfen. Dies bestätigt keinen persönlichen Anspruch."
        if locale == "de"
        else "Check the current status and conditions. "
        "This does not confirm a personal entitlement."
    )
    revision = notification.case.current_revision
    if (
        not revision.review_due_at
        or revision.review_due_at <= timezone.now()
        or notification.event_id
        and notification.event.revision_id != revision.pk
    ):
        body += "\n\n" + (
            "Historische Mitteilung: Veröffentlichung oder Überprüfungsstand haben sich geändert."
            if locale == "de"
            else "Historical notification: the publication or review status has changed."
        )
    body += (
        "\n\n"
        + ("E-Mail-Auswahl ändern: " if locale == "de" else "Manage these emails: ")
        + origin
        + unsubscribe
        + "#token="
        + token
    )
    return EmailMultiAlternatives(
        "[AnspruchRadar] " + content["title"], body, settings.DEFAULT_FROM_EMAIL, [email.email]
    )


def auth_message(payload):
    if not all(safe_target(email) for email in payload["to"]):
        return None
    user = User.objects.filter(pk=payload.get("user")).first() if payload.get("user") else None
    if payload.get("user") and (not user or not user.is_active):
        return None
    if "password_reset_key" in payload[
        "purpose"
    ] and not app_settings.PASSWORD_RESET_TOKEN_GENERATOR().check_token(user, payload.get("token")):
        return None
    if "email_confirmation" in payload["purpose"]:
        confirmation = get_emailconfirmation_model().from_key(payload.get("token", ""))
        if not confirmation or confirmation.email_address.user_id != user.pk:
            return None
    if (
        payload.get("password_stamp")
        and hashlib.sha256(user.password.encode()).hexdigest() != payload["password_stamp"]
    ):
        return None
    if (
        "email_confirmation" in payload["purpose"]
        and not EmailAddress.objects.filter(
            user=user, email__iexact=payload["to"][0], verified=False
        ).exists()
    ):
        return None
    message = EmailMultiAlternatives(
        payload["subject"], payload["body"], payload["from"], payload["to"]
    )
    for body, mimetype in payload["alternatives"]:
        message.attach_alternative(body, mimetype)
    return message


def transmit(message):
    """Connection failure is safe to retry; a lost DATA reply is not proof of rejection."""
    if settings.PUBLIC_MODE and (
        settings.EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend"
        or not all(safe_target(email) for email in message.to)
    ):
        return "failed"
    if (
        settings.EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend"
        and not settings.PUBLIC_MODE
        and settings.EMAIL_HOST not in {"mailpit", "smtp-fault"}
    ):
        return "failed"
    connection = get_connection(fail_silently=False)
    try:
        connection.open()
    except (OSError, smtplib.SMTPException):
        return "temporary"
    try:
        if settings.EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend":
            connection.send_messages([message])
        else:
            if not settings.PUBLIC_MODE and settings.EMAIL_HOST not in {"mailpit", "smtp-fault"}:
                return "failed"
            connection.connection.sendmail(
                message.from_email, message.to, message.message().as_bytes(linesep="\r\n")
            )
        return "accepted"
    except smtplib.SMTPRecipientsRefused as error:
        return (
            "temporary"
            if all(400 <= value[0] < 500 for value in error.recipients.values())
            else "failed"
        )
    except smtplib.SMTPResponseException as error:
        return "temporary" if 400 <= error.smtp_code < 500 else "failed"
    except (OSError, smtplib.SMTPException, UnicodeError):
        return "unknown"
    finally:
        try:
            connection.close()
        except (OSError, smtplib.SMTPException):
            pass


def terminal(row, state):
    row.state = state
    row.ciphertext = ""
    row.key_id = ""
    row.claim = None
    row.lease_until = None
    row.save()


def attempt(pk):
    if not settings.ENABLE_LOCAL_DELIVERY:
        return
    now = timezone.now()
    with transaction.atomic():
        initial = Delivery.objects.filter(pk=pk).first()
        if not initial:
            return
        # Serialize the start of a send against account closure, before locking
        # notifications/deliveries in the same order as private mutations.
        if initial.owner_id:
            owner = User.objects.select_for_update().filter(pk=initial.owner_id).first()
            if not owner or not owner.is_active:
                row = Delivery.objects.select_for_update().filter(pk=pk).first()
                if row and row.state in {"queued", "retry", "blocked"}:
                    terminal(row, "cancelled")
                return
        # Notification deletion and sending use the same lock order.
        if initial.notification_id:
            Notification.objects.select_for_update(of=("self",)).get(pk=initial.notification_id)
        row = (
            Delivery.objects.select_for_update(of=("self",))
            .select_related("notification__case__current_revision")
            .get(pk=pk)
        )
        if row.state in TERMINAL or row.state == "sending" or row.next_attempt_at > now:
            return
        if row.expires_at and row.expires_at <= now:
            terminal(row, "expired")
            return
        try:
            payload = decrypt(row.ciphertext)
            message = (
                auth_message(payload) if row.kind == "auth" else news_message(row.notification)
            )
        except Unavailable:
            row.state = "blocked"
            row.next_attempt_at = now + timedelta(minutes=1)
            row.save()
            return
        if message is None:
            terminal(row, "cancelled")
            return
        if row.kind == "news":
            pending = row.notification.reminderpoint_set.all()
            if not row.notification.event_id and pending.exists():
                row.expires_at = max(p.expires_at for p in pending)
        message.extra_headers["Message-ID"] = row.message_id
        row.state = "sending"
        row.attempts += 1
        row.claim = uuid.uuid4()
        claim = row.claim
        row.lease_until = now + timedelta(seconds=60)
        row.save()
    outcome = transmit(message)
    with transaction.atomic():
        row = Delivery.objects.select_for_update(of=("self",)).filter(pk=pk, claim=claim).first()
        if row:
            finish(row, outcome)


def finish(row, outcome):
    now = timezone.now()
    row.claim = None
    row.lease_until = None
    if outcome == "unknown" and row.kind == "news" and row.uncertain_retries == 0:
        row.uncertain_retries = 1
        row.state = "retry"
        row.next_attempt_at = now + timedelta(minutes=1)
        row.save()
    elif outcome == "temporary" and row.attempts < 3 and row.uncertain_retries == 0:
        row.state = "retry"
        row.next_attempt_at = now + timedelta(minutes=1 if row.attempts == 1 else 5)
        row.save()
    else:
        terminal(row, "failed" if outcome == "temporary" else outcome)


def recover_leases():
    for pk in Delivery.objects.filter(state="sending", lease_until__lte=timezone.now()).values_list(
        "pk", flat=True
    ):
        with transaction.atomic():
            row = Delivery.objects.select_for_update(of=("self",)).get(pk=pk)
            if row.state == "sending" and row.lease_until <= timezone.now():
                finish(row, "unknown")
