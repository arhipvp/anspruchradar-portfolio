import uuid
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.core import mail
from django.test import Client, override_settings
from django.utils import timezone
from test_accounts_saved import account as account
from test_accounts_saved import client_for, send
from test_editorial import event_values, publish

from apps.accounts.models import Watch
from apps.cases.editorial import confirm_event, withdraw_case
from apps.cases.models import ActionDeadline, CaseEvent
from apps.checks.limits import Unavailable
from apps.notifications import calendar
from apps.notifications.crypto import decrypt
from apps.notifications.models import (
    Delivery,
    EventReceipt,
    EventWithdrawal,
    Notification,
    ReminderPoint,
)
from apps.notifications.outbox import attempt, enqueue_auth, recover_leases
from apps.notifications.service import materialize_point, reconcile_case, withdraw_event
from apps.notifications.unsubscribe import make_token, use_token

pytestmark = pytest.mark.django_db


def event_for(editorial_case, editor, account, *, events=True, reminders=False):
    case, _ = editorial_case
    Watch.objects.create(
        user=account, company=case.companies.first(), events=events, reminders=reminders
    )
    revision = publish(editorial_case, editor)
    event = confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    return case, revision, event


def test_event_snapshot_dedup_and_atomic_intent(editorial_case, editor, account):
    case, revision, event = event_for(editorial_case, editor, account)
    assert (
        Notification.objects.count()
        == EventReceipt.objects.count()
        == Delivery.objects.count()
        == 1
    )
    with patch(
        "apps.notifications.service.ensure_delivery", side_effect=AssertionError("No replay")
    ):
        assert (
            confirm_event(
                case_id=case.pk,
                actor=editor,
                **{**event_values(revision), "confirmation_key": event.confirmation_key},
            ).pk
            == event.pk
        )
    row = Notification.objects.get()
    assert row.company_ids == [str(case.companies.first().pk)]
    assert decrypt(Delivery.objects.get().ciphertext) == {"notification": str(row.pk)}
    client, csrf = client_for(account)
    data = client.get("/api/v1/notifications/?locale=en").json()["results"][0]
    assert data["title"] == event.title_en and "evidence_note" not in str(data)
    assert data["companies"][0]["id"] == str(case.companies.first().pk)
    assert send(
        client, csrf, f"/api/v1/notifications/{row.pk}/", {"read": True}, method="patch"
    ).json()["read"]
    assert Client().get("/api/v1/notifications/").status_code == 401


def test_inbox_without_email_and_no_subscription_catchup(editorial_case, editor, account):
    case, revision, _ = event_for(editorial_case, editor, account, events=False)
    assert Notification.objects.count() == 1 and not Delivery.objects.exists()
    watch = Watch.objects.get()
    watch.events = True
    watch.save()
    reconcile_case(case)
    assert not Delivery.objects.exists()
    confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    assert Notification.objects.count() == 2 and Delivery.objects.count() == 1


def test_delete_cancels_and_owner_isolation(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    row = Notification.objects.get()
    client, csrf = client_for(account)
    from allauth.account.models import EmailAddress

    EmailAddress.objects.create(user=editor, email=editor.email, primary=True, verified=True)
    stranger = Client(enforce_csrf_checks=True)
    stranger.force_login(editor)
    stranger.get("/api/v1/preferences/")
    for pk in [row.pk, uuid.uuid4()]:
        assert (
            send(
                stranger,
                stranger.cookies["csrftoken"].value,
                f"/api/v1/notifications/{pk}/",
                {"read": True},
                method="patch",
            ).status_code
            == 404
        )
    assert (
        send(client, csrf, f"/api/v1/notifications/{row.pk}/", method="delete").status_code == 204
    )
    row.refresh_from_db()
    assert row.deleted_at and row.content == {}
    delivery = Delivery.objects.get()
    assert delivery.state == "cancelled" and not delivery.ciphertext
    attempt(delivery.pk)
    assert not mail.outbox
    assert EventReceipt.objects.count() == 1


def test_acceptance_is_not_delivery_and_payload_is_purged(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    row = Delivery.objects.get()
    attempt(row.pk)
    attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "accepted" and row.attempts == 1 and not row.ciphertext
    assert len(mail.outbox) == 1 and "#token=" in mail.outbox[0].body
    assert "evidence_note" not in mail.outbox[0].body and "Antworten" not in mail.outbox[0].body


def test_unknown_news_retries_exactly_once(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    row = Delivery.objects.get()
    with patch("apps.notifications.outbox.transmit", return_value="unknown") as transmit:
        attempt(row.pk)
        row.refresh_from_db()
        assert row.state == "retry" and row.uncertain_retries == 1
        Delivery.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now())
        attempt(row.pk)
        attempt(row.pk)
        row.refresh_from_db()
        assert row.state == "unknown" and row.attempts == 2 and transmit.call_count == 2
        assert not row.ciphertext


def test_temporary_retries_bounded_and_lost_worker_becomes_unknown(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    row = Delivery.objects.get()
    with patch("apps.notifications.outbox.transmit", return_value="temporary"):
        for _ in range(3):
            Delivery.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now())
            attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "failed" and row.attempts == 3
    Delivery.objects.filter(pk=row.pk).update(
        state="sending", lease_until=timezone.now() - timedelta(seconds=1)
    )
    recover_leases()
    row.refresh_from_db()
    assert row.state == "retry" and row.uncertain_retries == 1


def test_event_withdrawal_and_case_withdrawal_cancel(editorial_case, editor, account):
    case, revision, event = event_for(editorial_case, editor, account)
    withdraw_event(event, editor, "Synthetic correction")
    assert EventWithdrawal.objects.count() == 1 and Delivery.objects.get().state == "cancelled"
    from apps.notifications.api import dto

    notice = Notification.objects.select_related("case__current_revision").get()
    assert dto(notice, "en")["case_available"] is True
    assert CaseEvent.objects.get(pk=event.pk).title_en == event.title_en
    new = confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    withdraw_case(
        case_id=case.pk, actor=editor, revision_id=revision.pk, reason="Synthetic withdrawal"
    )
    assert not Delivery.objects.filter(state="queued").exists() and new.pk != event.pk
    notice.case.refresh_from_db()
    assert dto(notice, "en")["case_available"] is False


def test_missing_mail_key_rolls_back_event_and_notifications(editorial_case, editor, account):
    case, _ = editorial_case
    Watch.objects.create(user=account, company=case.companies.first(), events=True)
    revision = publish(editorial_case, editor)
    with override_settings(DELIVERY_KEYS={}):
        with pytest.raises(Unavailable):
            confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    assert not CaseEvent.objects.exists() and not Notification.objects.exists()


def test_scoped_unsubscribe_preview_confirmation_and_replay(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    row = Notification.objects.get()
    watch = Watch.objects.get()
    token = make_token(row, [watch], account.email)
    assert use_token(token, False, "de")["confirmed"] is False
    watch.refresh_from_db()
    assert watch.events
    assert use_token(token, True, "en")["confirmed"]
    watch.refresh_from_db()
    assert not watch.events and not watch.reminders
    assert Notification.objects.count() == 1 and Delivery.objects.get().state == "cancelled"
    from rest_framework.exceptions import NotFound

    with pytest.raises(NotFound):
        use_token(token, True, "de")


def test_unsubscribe_anonymous_csrf_and_bounded_input(editorial_case, editor, account):
    event_for(editorial_case, editor, account)
    watch = Watch.objects.get()
    token = make_token(Notification.objects.get(), [watch], account.email)
    client = Client(enforce_csrf_checks=True)
    assert client.get("/api/v1/email-unsubscribe/").status_code == 200
    csrf = client.cookies["csrftoken"].value
    assert (
        client.post(
            "/api/v1/email-unsubscribe/", {"token": token}, content_type="application/json"
        ).status_code
        == 403
    )
    with patch("apps.notifications.api.rate_limit"):
        assert (
            client.post(
                "/api/v1/email-unsubscribe/",
                {"token": token, "confirm": False},
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v1/email-unsubscribe/",
                {"token": token},
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
                HTTP_ORIGIN="https://other.test",
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/email-unsubscribe/",
                {"token": "x" * 33000},
                content_type="application/json",
                HTTP_X_CSRFTOKEN=csrf,
            ).status_code
            == 400
        )


@pytest.mark.parametrize(
    "date,month,offset",
    [
        ("2028-03-31", "2028-02-29", 1),
        ("2027-03-31", "2027-02-28", 1),
        ("2026-11-01", "2026-10-01", 2),
        ("2027-01-31", "2026-12-31", 1),
    ],
)
def test_calendar_month_end_leap_dst(date, month, offset):
    from datetime import date as Day

    deadline = SimpleNamespace(date=Day.fromisoformat(date), precision="date", instant=None)
    points = list(calendar.points(deadline))
    first = points[0][1]
    assert first.astimezone(calendar.BERLIN).date().isoformat() == month
    assert first.astimezone(calendar.BERLIN).hour == 10 and first.hour == 10 - offset
    assert points[0][2].astimezone(calendar.BERLIN).hour == 0


def deadline_case(editorial_case, editor, account):
    case, draft = editorial_case
    draft.actions[0]["deadlines"] = [
        {
            "source_index": 0,
            "precision": "date",
            "date": (timezone.localdate() + timedelta(days=40)).isoformat(),
            "timezone": "Europe/Berlin",
            "confirmation": "confirmed",
        }
    ]
    draft.save()
    Watch.objects.create(user=account, company=case.companies.first(), reminders=True)
    revision = publish(editorial_case, editor)
    return (
        case,
        draft,
        revision,
        ActionDeadline.objects.select_related("action__revision", "source").get(
            action__revision=revision
        ),
    )


def test_calendar_stable_republication_and_changed_date(editorial_case, editor, account):
    case, draft, revision, deadline = deadline_case(editorial_case, editor, account)
    assert ReminderPoint.objects.count() == 3
    keys = set(ReminderPoint.objects.values_list("pk", flat=True))
    draft.summary_en += " reviewed"
    draft.save()
    publish(editorial_case, editor)
    assert set(ReminderPoint.objects.values_list("pk", flat=True)) == keys
    assert not ReminderPoint.objects.filter(state="cancelled").exists()
    draft.actions[0]["deadlines"][0]["date"] = (
        timezone.localdate() + timedelta(days=45)
    ).isoformat()
    draft.save()
    publish(editorial_case, editor)
    assert ReminderPoint.objects.filter(state="cancelled").count() == 3
    assert ReminderPoint.objects.filter(state="pending").count() == 3


def test_reminder_window_freshness_and_merge(editorial_case, editor, account):
    case, draft, revision, deadline = deadline_case(editorial_case, editor, account)
    point = ReminderPoint.objects.filter(point="month").get()
    now = timezone.now()
    ReminderPoint.objects.filter(pk=point.pk).update(
        due_at=now - timedelta(minutes=1), expires_at=now + timedelta(hours=1)
    )
    materialize_point(point.pk)
    point.refresh_from_db()
    assert (
        point.state == "created" and Notification.objects.count() == Delivery.objects.count() == 1
    )
    # A second same-slot point attaches to the same not-yet-sent notice.
    other = ReminderPoint.objects.filter(point="week").get()
    ReminderPoint.objects.filter(pk=other.pk).update(
        due_at=point.due_at, expires_at=point.expires_at
    )
    materialize_point(other.pk)
    assert Notification.objects.count() == Delivery.objects.count() == 1
    expired = ReminderPoint.objects.get(point="three_days")
    expired.due_at = now - timedelta(days=1)
    expired.expires_at = now - timedelta(seconds=1)
    expired.save()
    materialize_point(expired.pk)
    expired.refresh_from_db()
    assert expired.state == "skipped"


def test_appearance_once_and_email_preferences(editorial_case, editor, account):
    case, draft, revision, deadline = deadline_case(editorial_case, editor, account)
    confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    assert ReminderPoint.objects.filter(point="appearance").count() == 1
    assert Notification.objects.count() == Delivery.objects.count() == 1
    confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    assert ReminderPoint.objects.filter(point="appearance").count() == 1
    assert Notification.objects.count() == 2 and Delivery.objects.count() == 1


def test_encrypted_auth_accepts_when_mail_is_down_and_key_rotation(account):
    from cryptography.fernet import Fernet
    from django.core.mail import EmailMultiAlternatives

    message = EmailMultiAlternatives(
        "Synthetic reset", "A private synthetic token", "noreply@example.test", [account.email]
    )
    from allauth.account import app_settings

    token = app_settings.PASSWORD_RESET_TOKEN_GENERATOR().make_token(account)
    row = enqueue_auth(message, "account/email/password_reset_key", {"user": account, "key": token})
    assert "synthetic token" not in row.ciphertext and row.kind == "auth"
    old = dict(__import__("django.conf", fromlist=["settings"]).settings.DELIVERY_KEYS)
    with override_settings(DELIVERY_KEYS={"new": Fernet.generate_key().decode(), **old}):
        assert decrypt(row.ciphertext)["body"] == message.body
        from io import StringIO

        from django.core.management import call_command

        call_command("rotate_delivery_payloads", stdout=StringIO())
        row.refresh_from_db()
        assert row.key_id == "new" and decrypt(row.ciphertext)["body"] == message.body
        payload = decrypt(row.ciphertext)
    from apps.notifications.crypto import encrypt

    row.key_id, row.ciphertext = encrypt(payload)
    row.save(update_fields=["key_id", "ciphertext"])
    with patch("apps.notifications.outbox.transmit", return_value="temporary"):
        attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "retry"
    row.next_attempt_at = timezone.now()
    row.save()
    attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "accepted" and not row.ciphertext


def test_queued_reset_uses_library_token_validity_after_state_change(account):
    from allauth.account import app_settings
    from django.core.mail import EmailMultiAlternatives

    token = app_settings.PASSWORD_RESET_TOKEN_GENERATOR().make_token(account)
    row = enqueue_auth(
        EmailMultiAlternatives(
            "Synthetic", "Synthetic reset", "noreply@example.test", [account.email]
        ),
        "account/email/password_reset_key",
        {"user": account, "key": token},
    )
    account.last_login = timezone.now()
    account.save(update_fields=["last_login"])
    attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "cancelled" and not row.ciphertext and not mail.outbox


@pytest.mark.parametrize("point,days", [("month", 6), ("week", 2), ("three_days", 2)])
def test_stale_deadline_requires_editor_and_does_not_send(
    editorial_case, editor, account, point, days
):
    case, draft, revision, deadline = deadline_case(editorial_case, editor, account)
    future = timezone.now() + timedelta(days=days)
    row = ReminderPoint.objects.get(point=point)
    ReminderPoint.objects.filter(pk=row.pk).update(
        due_at=future - timedelta(minutes=1), expires_at=future + timedelta(hours=1)
    )
    with patch("apps.notifications.service.timezone.now", return_value=future):
        materialize_point(row.pk)
    row.refresh_from_db()
    assert (
        row.state == "blocked"
        and not Notification.objects.exists()
        and not Delivery.objects.exists()
    )


def test_outbox_db_failure_rolls_back_signup():
    from django.contrib.auth import get_user_model
    from django.db import DatabaseError

    client = Client(enforce_csrf_checks=True)
    client.get("/_allauth/browser/v1/config")
    with (
        patch("apps.accounts.middleware.rate_limit"),
        patch(
            "apps.notifications.outbox.Delivery.objects.create",
            side_effect=DatabaseError("synthetic private diagnostic"),
        ),
    ):
        response = client.post(
            "/_allauth/browser/v1/auth/signup",
            {"email": "rollback-queue@example.test", "password": "Synthetic-password-123"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )
    assert response.status_code == 503 and b"diagnostic" not in response.content
    assert not get_user_model().objects.filter(email="rollback-queue@example.test").exists()


@pytest.mark.parametrize("path", ["config", "auth/session"])
def test_auth_transaction_entry_failure_is_safe(path):
    from django.db import DatabaseError

    with patch(
        "apps.accounts.middleware.transaction.atomic",
        side_effect=DatabaseError("synthetic private database diagnostic"),
    ):
        response = Client().get(f"/_allauth/browser/v1/{path}")
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
    assert b"diagnostic" not in response.content
    assert response["Cache-Control"] == "no-store"


def test_verified_inbox_database_failure_is_safe(account):
    from django.db import DatabaseError

    client, _ = client_for(account)
    with patch(
        "apps.notifications.api.Notification.objects.filter",
        side_effect=DatabaseError("synthetic private database diagnostic"),
    ):
        response = client.get("/api/v1/notifications/")
    assert response.status_code == 503 and b"diagnostic" not in response.content


def test_invalid_draft_deadline_shape_is_reviewable(editorial_case, editor):
    from django.core.exceptions import ValidationError

    case, draft = editorial_case
    draft.actions[0]["deadlines"] = None
    draft.save()
    with pytest.raises(ValidationError):
        publish(editorial_case, editor)
    case.refresh_from_db()
    assert case.current_revision_id is None


@pytest.mark.parametrize("value", ["2027-03-28T09:00:00+00:00", "2026-10-25T12:00:00+00:00"])
def test_exact_deadline_caps_sending_window_across_dst(value):
    from datetime import datetime

    instant = datetime.fromisoformat(value)
    deadline = SimpleNamespace(precision="instant", instant=instant)
    assert calendar.expiry(deadline, instant - timedelta(minutes=30)) == instant
    earlier = calendar.expiry(deadline, instant - timedelta(days=1))
    assert earlier < instant and earlier.astimezone(calendar.BERLIN).hour == 0


def test_expired_auth_payload_is_erased_without_an_attempt(account):
    from django.core.mail import EmailMultiAlternatives

    row = enqueue_auth(
        EmailMultiAlternatives(
            "Synthetic notice", "Synthetic private payload", "noreply@example.test", [account.email]
        ),
        "account/email/password_changed",
        {"user": account},
    )
    Delivery.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    with (
        override_settings(DELIVERY_KEYS={}),
        patch(
            "apps.notifications.outbox.transmit",
            side_effect=AssertionError("Expired mail must not be transmitted"),
        ),
    ):
        attempt(row.pk)
    row.refresh_from_db()
    assert row.state == "expired" and not row.ciphertext and row.attempts == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_event_commands_have_one_inbox_and_intent(editorial_case, editor, account):
    from concurrent.futures import ThreadPoolExecutor

    from django.contrib.auth import get_user_model
    from django.db import close_old_connections

    case, draft = editorial_case
    Watch.objects.create(user=account, company=case.companies.first(), events=True)
    revision = publish(editorial_case, editor)
    values = event_values(revision)

    def run():
        close_old_connections()
        try:
            actor = get_user_model().objects.get(pk=editor.pk)
            return confirm_event(case_id=case.pk, actor=actor, **values).pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(lambda _: run(), range(2)))
    assert result[0] == result[1]
    assert (
        Notification.objects.count()
        == EventReceipt.objects.count()
        == Delivery.objects.count()
        == 1
    )
