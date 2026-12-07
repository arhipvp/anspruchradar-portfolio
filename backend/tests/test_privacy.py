import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core.mail import EmailMultiAlternatives
from django.db import DatabaseError, close_old_connections, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import NotAuthenticated
from test_accounts_saved import PASSWORD, case_values, client_for, save, send
from test_accounts_saved import account as account
from test_discovery_api import discovery as discovery
from test_editorial import editor as editor
from test_editorial import editorial_case as editorial_case
from test_editorial import publish

from apps.accounts.models import Watch
from apps.checks.limits import Unavailable
from apps.checks.models import SavedCheck, SaveReceipt
from apps.notifications.models import Delivery, Notification
from apps.privacy.journal import pack, replay
from apps.privacy.models import Closure, PrivacyEvent
from apps.privacy.service import active_owner, close, export_file, purge_step, record, retain

pytestmark = pytest.mark.django_db


def reauthenticate(client, csrf, password=PASSWORD):
    response = send(
        client, csrf, "/_allauth/browser/v1/auth/reauthenticate", {"password": password}
    )
    assert response.status_code == 200, response.content


def other_user():
    user = get_user_model().objects.create_user("other-privacy@example.test", PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def test_confirmed_cleanup_and_expired_session_retention_continue_when_new_accounts_are_disabled(
    account,
):
    from django.contrib.sessions.models import Session

    from apps.privacy.tasks import purge

    close(account.pk, uuid.uuid4())
    Session.objects.create(
        session_key="expired-synthetic",
        session_data="",
        expire_date=timezone.now() - timedelta(seconds=1),
    )
    Session.objects.create(
        session_key="valid-synthetic",
        session_data="",
        expire_date=timezone.now() + timedelta(days=1),
    )
    with override_settings(ENABLE_LOCAL_ACCOUNTS=False):
        purge(str(account.pk))
        retain()
    assert not get_user_model().objects.filter(pk=account.pk).exists()
    assert Closure.objects.get(owner_id=account.pk).state == "complete"
    assert not Session.objects.filter(pk="expired-synthetic").exists()
    assert Session.objects.filter(pk="valid-synthetic").exists()


def drain(owner):
    for _ in range(30):
        purge_step(owner)
        if Closure.objects.get(pk=owner).state == "complete":
            return
    raise AssertionError("Bounded synthetic cleanup did not finish")


def test_export_requires_recent_library_auth_and_contains_only_owner_data(account, discovery):
    client, csrf = client_for(account)
    response = send(client, csrf, "/api/v1/account/export/")
    assert response.status_code == 409 and response.json()["code"] == "REAUTHENTICATION_REQUIRED"
    values = case_values(discovery)
    assert save(client, csrf, values).status_code == 201
    stranger = other_user()
    foreign, token = client_for(stranger)
    assert save(foreign, token, values).status_code == 201
    watch = Watch.objects.create(user=account, company=discovery[2], events=True)
    consent = record(account.pk, "consent", watch.pk, choices={"events": True, "reminders": False})
    foreign_event = record(stranger.pk, "saved", uuid.uuid4())
    reauthenticate(client, csrf)
    files = []

    def capture(user):
        output = export_file(user)
        files.append(output)
        return output

    with patch("apps.privacy.api.export_file", side_effect=capture):
        response = send(client, csrf, "/api/v1/account/export/")
    assert response.status_code == 200 and "attachment" in response["Content-Disposition"]
    assert response["Cache-Control"] == "private, no-store"
    body = b"".join(response.streaming_content)
    assert files and all(output.closed for output in files)
    value = json.loads(body)
    assert value["schema_version"] == 1 and value["account"]["id"] == str(account.pk)
    assert value["account"]["last_login"] and value["account"]["is_active"]
    assert value["privacy_history"][0]["id"] == str(consent.pk)
    assert value["privacy_history"][0]["choices"] == {"events": True, "reminders": False}
    assert str(foreign_event.pk).encode() not in body
    assert len(value["saved_checks"]) == len(value["companies"]) == 1
    assert value["saved_checks"][0]["historical"]["answers"] == values["answers"]
    assert stranger.email.encode() not in body
    for forbidden in [
        b"ciphertext",
        b"password",
        b"csrf_token",
        b"evidence_note",
        b"recovery_codes",
    ]:
        assert forbidden not in body
    with patch(
        "allauth.account.internal.flows.reauthentication.time.time", return_value=time.time() + 301
    ):
        assert send(client, csrf, "/api/v1/account/export/").status_code == 409


@pytest.mark.parametrize(
    "failure", ["missing-key", "corrupt-ciphertext", "corrupt-shape", "response-error"]
)
def test_export_key_failure_does_not_emit_partial_file(account, discovery, failure):
    import tempfile

    original = tempfile.TemporaryFile
    files = []

    def temporary(*args, **kwargs):
        output = original(*args, **kwargs)
        files.append(output)
        return output

    client, csrf = client_for(account)
    save(client, csrf, case_values(discovery))
    reauthenticate(client, csrf)
    if failure == "corrupt-ciphertext":
        SavedCheck.objects.update(ciphertext="broken-synthetic-ciphertext")
    elif failure == "corrupt-shape":
        from apps.checks.crypto import encrypt

        key, token = encrypt({"schema_version": 1, "title": {}})
        SavedCheck.objects.update(key_id=key, ciphertext=token)
    with patch("apps.privacy.service.tempfile.TemporaryFile", side_effect=temporary):
        with override_settings(**({"SAVED_CHECK_KEYS": {}} if failure == "missing-key" else {})):
            if failure == "response-error":
                with patch("apps.privacy.api.FileResponse", side_effect=OSError):
                    response = send(client, csrf, "/api/v1/account/export/")
            else:
                response = send(client, csrf, "/api/v1/account/export/")
    assert response.status_code == 503 and not response.streaming
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
    assert files and all(output.closed for output in files)


def test_closure_revokes_all_sessions_cancels_and_purges_without_answer_key(account, discovery):
    client, csrf = client_for(account)
    second, _ = client_for(account)
    stranger = other_user()
    foreign, _ = client_for(stranger)
    save(client, csrf, case_values(discovery))
    Watch.objects.create(user=account, company=discovery[2], events=True)
    Delivery.objects.create(
        owner=account,
        kind="auth",
        ciphertext="private synthetic payload",
        key_id="unavailable",
        message_id="synthetic-close",
    )
    key = str(uuid.uuid4())
    reauthenticate(client, csrf)
    assert (
        send(
            client,
            csrf,
            "/api/v1/account/close/",
            {"confirm": False, "expected_owner_id": str(account.pk)},
            HTTP_IDEMPOTENCY_KEY=key,
        ).status_code
        == 400
    )
    with override_settings(SAVED_CHECK_KEYS={}):
        response = send(
            client,
            csrf,
            "/api/v1/account/close/",
            {"confirm": True, "expected_owner_id": str(account.pk)},
            HTTP_IDEMPOTENCY_KEY=key,
        )
        assert response.status_code == 202
        assert response.json()["access_revoked"] and response.json()["cleanup"] == "pending"
        account.refresh_from_db()
        assert not account.is_active and not account.has_usable_password()
        assert second.get("/api/v1/preferences/").status_code == 401
        assert Delivery.objects.get().state == "cancelled" and not Delivery.objects.get().ciphertext
        assert Closure.objects.count() == 1 and SavedCheck.objects.count() == 1
        drain(account.pk)
    assert not get_user_model().objects.filter(pk=account.pk).exists()
    assert SavedCheck.objects.count() == SaveReceipt.objects.count() == Watch.objects.count() == 0
    assert not EmailAddress.objects.filter(user_id=account.pk).exists()
    assert foreign.get("/api/v1/preferences/").status_code == 200
    assert Closure.objects.get(pk=account.pk).state == "complete"
    assert PrivacyEvent.objects.filter(owner_id=account.pk, kind="account").count() == 1


@pytest.mark.parametrize("former", [False, True])
def test_editorial_owner_cannot_close_immutable_history(editorial_case, editor, former):
    publish(editorial_case, editor)
    EmailAddress.objects.create(user=editor, email=editor.email, verified=True, primary=True)
    if former:
        editor.is_staff = editor.is_superuser = False
        editor.save(update_fields=["is_staff", "is_superuser"])
    client, csrf = client_for(editor)
    reauthenticate(client, csrf, "synthetic-password")
    response = send(
        client,
        csrf,
        "/api/v1/account/close/",
        {"confirm": True, "expected_owner_id": str(editor.pk)},
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )
    assert (
        response.status_code == 409
        and response.json()["code"] == "EDITORIAL_ACCOUNT_REQUIRES_OPERATOR"
    )
    editor.refresh_from_db()
    assert editor.is_active and not Closure.objects.exists()


def test_closure_confirmation_is_bound_to_the_displayed_owner(account):
    other = other_user()
    client, csrf = client_for(other)
    reauthenticate(client, csrf)
    response = send(
        client,
        csrf,
        "/api/v1/account/close/",
        {"confirm": True, "expected_owner_id": str(account.pk)},
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )
    assert response.status_code == 409 and response.json()["code"] == "ACCOUNT_CHANGED"
    account.refresh_from_db()
    other.refresh_from_db()
    assert account.is_active and other.is_active and not Closure.objects.exists()


def test_individual_deletions_are_journaled_and_replay_is_owner_scoped(account, discovery):
    client, csrf = client_for(account)
    row = save(client, csrf, case_values(discovery)).json()
    assert (
        send(
            client, csrf, f"/api/v1/saved-checks/{row['id']}/", method="delete", HTTP_IF_MATCH='"1"'
        ).status_code
        == 204
    )
    watch = Watch.objects.create(user=account, company=discovery[2], events=True, reminders=True)
    response = send(
        client, csrf, f"/api/v1/watches/{discovery[2].pk}/", {"events": False}, method="put"
    )
    assert response.status_code == 200
    notification = Notification.objects.create(owner=account, case=discovery[0], content={})
    assert (
        send(client, csrf, f"/api/v1/notifications/{notification.pk}/", method="delete").status_code
        == 204
    )
    token = pack()
    Watch.objects.filter(pk=watch.pk).update(events=True, consent_version=1)
    Notification.objects.filter(pk=notification.pk).update(
        deleted_at=None, content={"private": "restored synthetic content"}
    )
    assert replay(token) == 3
    assert replay(token) == 3
    watch.refresh_from_db()
    notification.refresh_from_db()
    assert not watch.events and watch.reminders
    assert notification.deleted_at and notification.content == {}
    stranger = other_user()
    foreign = Watch.objects.create(user=stranger, company=discovery[2], events=True)
    record(account.pk, "watch", foreign.pk)
    replay(pack())
    assert Watch.objects.filter(pk=foreign.pk).exists()


def test_journal_tamper_staleness_and_database_update_guard(account):
    row = record(account.pk, "saved", uuid.uuid4())
    blob = pack()
    with pytest.raises(Unavailable):
        replay("broken-" + blob)
    with patch(
        "apps.privacy.journal.timezone.now", return_value=timezone.now() + timedelta(days=2)
    ):
        with pytest.raises(ValueError):
            replay(blob)
    with pytest.raises(DatabaseError), transaction.atomic():
        PrivacyEvent.objects.filter(pk=row.pk).update(kind="account")


def test_cleanup_retention_boundaries_do_not_remove_saved_history(account, discovery):
    now = timezone.now()
    client, csrf = client_for(account)
    save(client, csrf, case_values(discovery))
    SavedCheck.objects.update(
        created_at=now - timedelta(days=365), updated_at=now - timedelta(days=365)
    )
    recent = record(account.pk, "saved", uuid.uuid4())
    old = PrivacyEvent.objects.create(
        owner_id=account.pk,
        target_id=uuid.uuid4(),
        kind="saved",
        created_at=now - timedelta(days=36),
    )
    notice = Notification.objects.create(owner=account, case=discovery[0], content={})
    delivery = Delivery.objects.create(
        owner=account,
        notification=notice,
        kind="news",
        state="accepted",
        message_id="actual-synthetic-message-id",
        attempts=3,
        uncertain_retries=1,
    )
    Delivery.objects.filter(pk=delivery.pk).update(updated_at=now - timedelta(days=31))
    with patch("apps.privacy.service.timezone.now", return_value=now):
        retain()
    delivery.refresh_from_db()
    assert (
        delivery.state == "accepted" and delivery.uncertain_retries == 1 and delivery.attempts == 0
    )
    assert delivery.message_id.startswith("purged:")
    assert (
        PrivacyEvent.objects.filter(pk=recent.pk).exists()
        and not PrivacyEvent.objects.filter(pk=old.pk).exists()
    )
    assert SavedCheck.objects.count() == 1


def test_export_quota_and_late_job_without_owner_are_safe(account):
    client, csrf = client_for(account)
    reauthenticate(client, csrf)
    for _ in range(2):
        response = send(client, csrf, "/api/v1/account/export/")
        assert response.status_code == 200
        b"".join(response.streaming_content)
    response = send(client, csrf, "/api/v1/account/export/")
    assert response.status_code == 429 and response["Retry-After"] == "3600"
    purge_step(uuid.uuid4())


@pytest.mark.django_db(transaction=True)
def test_pending_close_serializes_against_a_late_private_writer(account):
    holding, trying, release = threading.Event(), threading.Event(), threading.Event()
    owner, key = account.pk, uuid.uuid4()

    def closing():
        close_old_connections()
        try:
            with transaction.atomic():
                close(owner, key)
                holding.set()
                assert release.wait(10)
        finally:
            close_old_connections()

    def writer():
        close_old_connections()
        try:
            assert holding.wait(10)
            with transaction.atomic():
                trying.set()
                active_owner(owner)
                raise AssertionError("A late writer was allowed after closure")
        except NotAuthenticated:
            return "revoked"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        closing_task = pool.submit(closing)
        writer_task = pool.submit(writer)
        assert trying.wait(10)
        release.set()
        closing_task.result()
        assert writer_task.result() == "revoked"
    assert close(owner, key).request_key == key
    assert Closure.objects.count() == 1


@pytest.mark.django_db(transaction=True)
@override_settings(ENABLE_LOCAL_DELIVERY=True, DELIVERY_WAKE=False)
def test_close_serializes_with_smtp_start_but_cannot_retract_started_transmission(account):
    from apps.notifications.outbox import attempt, enqueue_auth
    from apps.privacy.service import cancel

    row = enqueue_auth(
        EmailMultiAlternatives("Synthetic closure race", "Synthetic body", to=[account.email]),
        "account/mail/account_already_exists",
        {"user": account},
    )
    held, trying, release = threading.Event(), threading.Event(), threading.Event()

    def paused_cancel(owner):
        held.set()
        assert release.wait(10)
        cancel(owner)

    def closing():
        close_old_connections()
        try:
            close(account.pk, uuid.uuid4())
        finally:
            close_old_connections()

    def sending():
        close_old_connections()
        try:
            assert held.wait(10)
            trying.set()
            attempt(row.pk)
        finally:
            close_old_connections()

    with patch("apps.privacy.service.cancel", side_effect=paused_cancel):
        with patch("apps.notifications.outbox.transmit") as transmit:
            with ThreadPoolExecutor(max_workers=2) as pool:
                closure = pool.submit(closing)
                sender = pool.submit(sending)
                assert trying.wait(10)
                release.set()
                closure.result()
                sender.result()
            transmit.assert_not_called()
    row.refresh_from_db()
    assert row.state == "cancelled" and Closure.objects.count() == 1

    # A separate active account has already crossed the SMTP start boundary.
    other = other_user()
    begun = enqueue_auth(
        EmailMultiAlternatives("Synthetic in flight", "Synthetic body", to=[other.email]),
        "account/mail/account_already_exists",
        {"user": other},
    )
    started, finish = threading.Event(), threading.Event()

    def transfer(message):
        started.set()
        assert finish.wait(10)
        return "accepted"

    def in_flight():
        close_old_connections()
        try:
            attempt(begun.pk)
        finally:
            close_old_connections()

    with patch("apps.notifications.outbox.transmit", side_effect=transfer):
        with ThreadPoolExecutor(max_workers=1) as pool:
            sender = pool.submit(in_flight)
            assert started.wait(10)
            close(other.pk, uuid.uuid4())
            begun.refresh_from_db()
            assert begun.state == "sending"
            finish.set()
            sender.result()
    begun.refresh_from_db()
    assert begun.state == "accepted"


@pytest.mark.django_db(transaction=True)
def test_login_finishing_after_closure_cannot_restore_access(account):
    from django.test import Client

    from apps.accounts.adapter import ClosedAccountAdapter

    browser = Client(enforce_csrf_checks=True)
    browser.get("/_allauth/browser/v1/config")
    csrf = browser.cookies["csrftoken"].value
    ready, resume = threading.Event(), threading.Event()
    original = ClosedAccountAdapter.login

    def paused(self, request, user):
        ready.set()
        assert resume.wait(10)
        return original(self, request, user)

    def signing_in():
        close_old_connections()
        try:
            return send(
                browser,
                csrf,
                "/_allauth/browser/v1/auth/login",
                {"email": account.email, "password": PASSWORD},
            )
        finally:
            close_old_connections()

    with patch.object(ClosedAccountAdapter, "login", paused):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(signing_in)
            assert ready.wait(10)
            close(account.pk, uuid.uuid4())
            resume.set()
            pending.result()
    assert browser.get("/api/v1/preferences/").status_code == 401
    account.refresh_from_db()
    assert not account.is_active and not account.has_usable_password()


def test_retention_preserves_exact_cutoffs_and_deletes_older_rows(account, discovery):
    from apps.editorial_signals.crypto import encrypt
    from apps.editorial_signals.models import Signal
    from apps.privacy.tasks import sweep

    now = timezone.now()
    for older in (False, True):
        delta = timedelta(microseconds=1) if older else timedelta()
        event = PrivacyEvent.objects.create(
            owner_id=account.pk,
            target_id=uuid.uuid4(),
            kind="saved",
            created_at=now - timedelta(days=35) - delta,
        )
        notice = Notification.objects.create(owner=account, case=discovery[0], content={})
        delivery = Delivery.objects.create(
            owner=account,
            notification=notice,
            kind="news",
            state="accepted",
            message_id="synthetic-cutoff-" + uuid.uuid4().hex,
        )
        Delivery.objects.filter(pk=delivery.pk).update(updated_at=now - timedelta(days=30) - delta)
        key, token = encrypt({"url": "https://example.test/", "description": "synthetic"})
        signal = Signal.objects.create(
            request_key=uuid.uuid4(),
            fingerprint="synthetic",
            key_id=key,
            ciphertext=token,
            state="closed",
            closed_at=now - timedelta(days=90) - delta,
        )
        with patch("apps.privacy.service.timezone.now", return_value=now):
            sweep()
        assert PrivacyEvent.objects.filter(pk=event.pk).exists() is not older
        assert Signal.objects.filter(pk=signal.pk).exists() is not older
        delivery.refresh_from_db()
        assert delivery.message_id.startswith("purged:") is older


@pytest.mark.parametrize("frame", ["pending-login", "auth-metadata"])
def test_cleanup_removes_unfinished_authentication_without_removing_foreign_session(account, frame):
    from allauth.account.internal.stagekit import LOGIN_SESSION_KEY
    from allauth.account.models import Login
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session

    from apps.privacy.session_cleanup import OWNER_KEY

    def staged(user):
        session = SessionStore()
        if frame == "pending-login":
            session[LOGIN_SESSION_KEY] = Login(user=user, email=user.email).serialize()
        else:
            session[OWNER_KEY] = str(user.pk)
            session["account_authentication_methods"] = [
                {"method": "password", "email": user.email}
            ]
        session.save()
        return session.session_key

    own = staged(account)
    foreign = staged(other_user())
    close(account.pk, uuid.uuid4())
    drain(account.pk)
    assert not Session.objects.filter(pk=own).exists()
    assert Session.objects.filter(pk=foreign).exists()


@pytest.mark.django_db(transaction=True)
def test_late_authentication_metadata_is_discarded_after_commit_without_the_broker(account):
    from allauth.account.internal.flows.login import record_authentication
    from django.contrib.sessions.backends.db import SessionStore
    from django.contrib.sessions.models import Session
    from django.test import RequestFactory

    from apps.privacy.session_cleanup import OWNER_KEY

    request = RequestFactory().get("/")
    request.session = SessionStore()
    record_authentication(request, account, method="password", email=account.email)
    assert request.session[OWNER_KEY] == str(account.pk)
    close(account.pk, uuid.uuid4())
    drain(account.pk)
    # A request that began before closure finishes writing its library metadata late.
    request.session.save()
    assert not Session.objects.filter(pk=request.session.session_key).exists()
    assert Closure.objects.get(pk=account.pk).state == "complete"
