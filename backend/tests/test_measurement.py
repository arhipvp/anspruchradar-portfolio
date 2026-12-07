import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from urllib.error import URLError

import pytest
from django.db import DatabaseError, close_old_connections, transaction
from django.test import Client, override_settings
from django.utils import timezone
from test_accounts_saved import account as account

from apps.checks.limits import Unavailable
from apps.editorial_signals.crypto import encrypt
from apps.measurement import journal, service
from apps.measurement.models import Consent, Erasure, Grant, Outbox, Withdrawal
from apps.privacy.service import close, export_file

pytestmark = pytest.mark.django_db
PATH = "/api/v1/analytics/consent/"


def client(user=None):
    value = Client(enforce_csrf_checks=True, HTTP_X_REAL_IP=uuid.uuid4().hex)
    if user:
        value.force_login(user)
    state = value.get(PATH)
    assert state.status_code == 200, state.content
    return value, state.json()


def choose(c, state, allowed, **extra):
    return c.put(
        PATH,
        data=json.dumps(
            {
                "allowed": allowed,
                "adult": True,
                "notice_version": state["notice_version"],
                "context": state["context"],
                "revision": state["revision"],
                **extra,
            }
        ),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=state["csrf_token"],
    )


def event(c, state, **changes):
    values = {
        "event_id": str(uuid.uuid4()),
        "flow_id": str(uuid.uuid4()),
        "name": "scenario_open",
        "scenario": "case-check",
        "locale": "de",
        **{key: state[key] for key in ("context", "grant", "revision")},
        **changes,
    }
    return c.post(
        "/api/v1/analytics/events/",
        data=json.dumps(values),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=state["csrf_token"],
    )


def enabled(user=None):
    c, state = client(user)
    response = choose(c, state, True)
    assert response.status_code == 200, response.content
    return c, response.json()


def test_background_read_cannot_replace_rotated_or_missing_csrf_cookie():
    c = Client(enforce_csrf_checks=True)
    quiet = c.get(PATH + "?csrf=0")
    assert quiet.status_code == 200
    assert quiet.json()["csrf_token"] == ""
    assert "csrftoken" not in quiet.cookies
    assert not Consent.objects.exists()
    _, state = client()
    old = Client(enforce_csrf_checks=True)
    old.cookies["csrftoken"] = "a" * 32
    delayed = old.get(PATH + "?csrf=0")
    assert delayed.status_code == 200 and "csrftoken" not in delayed.cookies
    assert (
        c.put(
            PATH,
            data=json.dumps({"allowed": False, "context": "browser", "revision": 0}),
            content_type="application/json",
        ).status_code
        == 403
    )
    assert state["csrf_token"]


def test_no_subject_or_cookie_before_choice_and_explicit_denial():
    c, state = client()
    assert not state["allowed"] and state["grant"] is None and state["revision"] == 0
    assert not Consent.objects.exists() and not Grant.objects.exists()
    assert service.COOKIE not in c.cookies
    response = choose(c, state, False)
    assert response.status_code == 200 and not response.json()["allowed"]
    assert Consent.objects.count() == 1 and not Grant.objects.exists()
    assert not Outbox.objects.exists() and not Erasure.objects.exists()
    assert response["Cache-Control"] == "private, no-store"


def test_receiver_canonical_host_bypasses_environment_proxy_and_never_redirects(monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.error import HTTPError

    received, mode = [], {"redirect": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.headers["Host"], self.headers["Authorization"]))
            self.send_response(302 if mode["redirect"] else 202)
            if mode["redirect"]:
                self.send_header("Location", "/another-project/")
            self.end_headers()
            self.wfile.write(b'{"accepted":true}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    try:
        with override_settings(
            ANALYTICS_URL=f"http://127.0.0.1:{server.server_port}",
            ANALYTICS_HTTP_HOST="localhost",
            ANALYTICS_INGEST_TOKEN="synthetic-transport-test",
        ):
            assert service.transmit("events", {"test": True}) is True
            assert received == [("localhost", "Bearer synthetic-transport-test")]
            mode["redirect"] = True
            with pytest.raises(HTTPError) as error:
                service.transmit("events", {"test": True})
            assert error.value.code == 302 and len(received) == 2
            with override_settings(ANALYTICS_HTTP_HOST="localhost\r\nX-Untrusted: yes"):
                with pytest.raises(Unavailable):
                    service.transmit("events", {})
            assert len(received) == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def test_permission_needs_an_explicit_adult_declaration_and_unknown_old_grants_stay_off():
    c, state = client()
    for value in (False, "true", 1):
        assert choose(c, state, True, adult=value).status_code == 400
    assert not Consent.objects.exists() and not Grant.objects.exists()
    accepted = choose(c, state, True).json()
    grant = Grant.objects.get(pk=accepted["grant"])
    assert grant.adult_declared
    Grant.objects.filter(pk=grant.pk).update(adult_declared=False)
    assert not c.get(PATH).json()["allowed"]
    assert event(c, accepted).status_code == 409
    assert choose(c, c.get(PATH).json(), False, adult=False).status_code == 200
    assert Erasure.objects.filter(pseudonym=grant.pseudonym).exists()


def test_refresh_clears_a_revoked_cookie_when_a_withdrawal_response_was_lost():
    c, state = enabled()
    with transaction.atomic():
        service.revoke_locked(Consent.objects.select_for_update().get(grant__pk=state["grant"]))
    assert service.COOKIE in c.cookies
    response = c.get(PATH)
    assert not response.json()["allowed"] and response.cookies[service.COOKIE]["max-age"] == 0
    assert Erasure.objects.count() == 1


def test_guest_cookie_expiry_hmac_and_no_foreign_grant_authority():
    a, state = enabled()
    b, foreign = enabled()
    cookie = a.cookies[service.COOKIE]
    assert (
        cookie["httponly"] and cookie["samesite"] == "Lax" and int(cookie["max-age"]) == 90 * 86400
    )
    grant = Grant.objects.get(pk=state["grant"])
    assert grant.kind == "browser" and grant.consent.owner_id is None
    assert len(grant.pseudonym) == 64 and str(grant.pk) not in grant.pseudonym
    assert grant.expires_at > timezone.now() + timedelta(days=89)
    assert event(b, foreign, grant=state["grant"]).status_code == 409
    assert not Outbox.objects.exists()
    a.cookies[service.COOKIE] = str(uuid.uuid4())
    assert not a.get(PATH).json()["allowed"]


def test_dedup_owner_namespace_and_strict_payload(account):
    a, first = enabled(account)
    b, second = enabled()
    same, flow = str(uuid.uuid4()), str(uuid.uuid4())
    assert event(a, first, event_id=same, flow_id=flow).json() == {"accepted": True}
    row = Outbox.objects.get()
    at = row.occurred_at
    assert event(a, first, event_id=same, flow_id=flow).json() == {"accepted": False}
    assert Outbox.objects.get(pk=row.pk).occurred_at == at
    assert event(a, first, event_id=same, flow_id=flow, locale="en").status_code == 409
    assert event(b, second, event_id=same, flow_id=flow).status_code == 202
    assert Outbox.objects.values("event_id").distinct().count() == 2
    for key, value in (
        ("answers", {}),
        ("subject_id", "a" * 64),
        ("synthetic", False),
        ("occurred_at", timezone.now().isoformat()),
        ("email", "private@example.test"),
        ("page", "https://example.test/?private"),
    ):
        assert event(a, first, **{key: value}).status_code == 400


def test_csrf_foreign_origin_disabled_and_missing_key():
    c, state = client()
    values = {"allowed": True, "context": state["context"], "revision": 0}
    assert c.put(PATH, data=json.dumps(values), content_type="application/json").status_code == 403
    assert (
        c.put(
            PATH,
            data=json.dumps(values),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=state["csrf_token"],
            HTTP_ORIGIN="https://foreign.example",
        ).status_code
        == 403
    )
    with override_settings(ANALYTICS_SUBJECT_KEY=""):
        assert choose(c, state, True).status_code == 503
    assert not Grant.objects.exists() and not Consent.objects.exists()
    with override_settings(ENABLE_MEASUREMENT=False):
        assert c.get(PATH).json()["enabled"] is False
        assert choose(c, state, True).status_code == 404


def test_revoke_cancels_pending_survives_counter_failure_and_renews_identity():
    c, state = enabled()
    assert event(c, state).status_code == 202
    before = Grant.objects.get()
    with patch(
        "apps.measurement.api.rate_limit",
        side_effect=AssertionError("Withdrawal must not depend on counter"),
    ):
        revoked = choose(c, state, False)
    assert revoked.status_code == 200 and not revoked.json()["allowed"]
    assert Outbox.objects.get().state == "cancelled"
    assert Erasure.objects.get().pseudonym == before.pseudonym
    assert Withdrawal.objects.count() == 1
    assert event(c, state).status_code == 409
    assert choose(c, state, True).status_code == 409
    renewed = choose(c, revoked.json(), True)
    assert renewed.status_code == 200 and renewed.json()["grant"] != state["grant"]
    assert Grant.objects.exclude(pk=before.pk).get().pseudonym != before.pseudonym
    assert choose(c, revoked.json(), False).status_code == 409


def test_guest_history_not_moved_into_account_and_stale_account_context(account):
    c, guest = enabled()
    assert event(c, guest).status_code == 202
    c.force_login(account)
    state = c.get(PATH).json()
    assert not state["allowed"] and state["context"] == "account:" + str(account.pk)
    assert event(c, guest).status_code == 409
    account_state = choose(c, state, True).json()
    assert Grant.objects.get(pk=account_state["grant"]).kind == "account"
    assert Grant.objects.get(pk=guest["grant"]).consent.owner_id is None
    c.logout()
    assert choose(c, account_state, False).status_code == 403
    fresh = c.get(PATH).json()
    assert choose(c, {**account_state, "csrf_token": fresh["csrf_token"]}, False).status_code == 409


def test_local_denial_blocks_events_before_receiver_confirmation_and_new_consent_rotates():
    c, old = enabled()
    c.cookies[service.DENIED_COOKIE] = "1"
    pending = c.get(PATH).json()
    assert not pending["allowed"] and pending["withdrawal_pending"]
    assert event(c, old).status_code == 409
    renewed = choose(c, pending, True)
    assert renewed.status_code == 200 and renewed.json()["grant"] != old["grant"]
    assert Erasure.objects.count() == 1
    assert renewed.cookies[service.DENIED_COOKIE]["max-age"] == 0


def test_global_collection_off_and_key_loss_do_not_disable_withdrawal():
    c, state = enabled()
    event(c, state)
    with override_settings(ENABLE_MEASUREMENT=False, ANALYTICS_SUBJECT_KEY=""):
        assert event(c, state).status_code == 404
        response = choose(c, state, False)
        assert response.status_code == 200 and not response.json()["allowed"]
        assert Erasure.objects.get().state == "pending"
        from apps.measurement.tasks import remove

        with patch("apps.measurement.service.transmit", return_value=True):
            remove(str(Erasure.objects.get().pk))
    assert Erasure.objects.get().state == "complete"


def test_only_documented_methods_and_explicit_json_boolean_are_accepted():
    c, state = client()
    assert (
        c.post(
            PATH, {}, content_type="application/json", HTTP_X_CSRFTOKEN=state["csrf_token"]
        ).status_code
        == 405
    )
    assert c.get("/api/v1/analytics/events/").status_code == 405
    for value in ["true", "false", 1, 0, None]:
        assert choose(c, state, value).status_code == 400
    assert not Consent.objects.exists()


def test_idempotent_choice_does_not_extend_the_original_browser_identifier_lifetime():
    c, state = enabled()
    grant = Grant.objects.get()
    with patch(
        "apps.measurement.service.timezone.now", return_value=grant.created_at + timedelta(days=80)
    ):
        result = choose(c, state, True)
    assert result.json()["grant"] == state["grant"]
    assert 0 < result.cookies[service.COOKIE]["max-age"] <= 10 * 86400 + 1


def test_broker_failure_preserves_intent_and_publication_lease_bounds_duplicate_jobs():
    from kombu.exceptions import OperationalError

    from apps.measurement.tasks import publish_due, send

    c, state = enabled()
    event(c, state)
    now = timezone.now()
    with patch.object(send, "apply_async", side_effect=OperationalError):
        assert not publish_due(Outbox, send, now)
    assert Outbox.objects.get().state == "pending"
    with patch.object(send, "apply_async") as publish:
        assert publish_due(Outbox, send, now + timedelta(minutes=4))
        publish.assert_not_called()
        assert publish_due(Outbox, send, now + timedelta(minutes=5))
        publish.assert_called_once()
        assert publish.call_args.kwargs["expires"] == 300


def test_new_notice_never_silently_authorizes_old_permission_or_old_queued_events():
    c, state = enabled()
    event(c, state)
    with patch("apps.measurement.service.NOTICE", "synthetic-new-notice-v2"):
        newer = c.get(PATH).json()
        assert not newer["allowed"] and newer["notice_version"] != state["notice_version"]
        assert choose(c, state, True).status_code == 409
        assert event(c, state).status_code == 409
        with patch("apps.measurement.service.transmit") as receiver:
            service.deliver(Outbox.objects.get().pk)
            receiver.assert_not_called()
        assert choose(c, newer, False).status_code == 200
        newer = c.get(PATH).json()
        accepted = choose(c, newer, True)
        assert accepted.status_code == 200 and accepted.json()["grant"] != state["grant"]
    assert set(Grant.objects.values_list("notice_version", flat=True)) == {
        service.NOTICE,
        "synthetic-new-notice-v2",
    }


def test_queue_limit_sender_payload_retry_and_receiver_duplicate():
    c, state = enabled()
    with override_settings(ANALYTICS_OUTBOX_LIMIT=0):
        assert event(c, state).status_code == 503
    assert event(c, state).status_code == 202
    row = Outbox.objects.get()
    before = row.occurred_at
    with patch("apps.measurement.service.transmit", side_effect=URLError("synthetic outage")):
        service.deliver(row.pk)
    row.refresh_from_db()
    assert row.state == "pending" and row.attempts == 1 and row.occurred_at == before
    assert row.failure_code == "RECEIVER_UNAVAILABLE"
    Outbox.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))
    with patch("apps.measurement.service.transmit", return_value=False) as transport:
        service.deliver(row.pk)
    payload = transport.call_args.args[1]
    assert set(payload) == {
        "event_id",
        "subject_id",
        "subject_kind",
        "name",
        "occurred_at",
        "scenario",
        "flow_id",
        "page",
        "locale",
        "synthetic",
    }
    assert payload["page"] == "case_check" and payload["synthetic"] is True
    row.refresh_from_db()
    assert row.state == "acknowledged" and row.occurred_at == before


def test_stale_outbox_not_backdated_or_delivered():
    c, state = enabled()
    event(c, state)
    row = Outbox.objects.get()
    Outbox.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(microseconds=1))
    with patch("apps.measurement.service.transmit") as transport:
        service.deliver(row.pk)
    assert not transport.called and Outbox.objects.get().state == "expired"


def test_close_revokes_and_export_excludes_identifiers(account):
    c, state = enabled(account)
    event(c, state)
    output = export_file(account)
    try:
        exported = json.load(output)
    finally:
        output.close()
    assert exported["analytics_permission"]["allowed"]
    assert "browser_key" not in json.dumps(exported) and "pseudonym" not in json.dumps(exported)
    close(account.pk, uuid.uuid4())
    assert not Consent.objects.get(owner_id=account.pk).allowed
    assert Erasure.objects.count() == 1 and Outbox.objects.get().state == "cancelled"
    with patch("apps.measurement.service.transmit") as transport:
        service.deliver(Outbox.objects.get().pk)
    assert not transport.called


def test_erasure_retries_and_journal_replay_without_resurrection():
    c, state = enabled()
    event(c, state)
    choose(c, state, False)
    envelope = journal.pack()
    row = Erasure.objects.get()
    with patch("apps.measurement.service.transmit", side_effect=URLError("down")):
        service.erase(row.pk)
    row.refresh_from_db()
    assert row.state == "pending" and row.attempts == 1
    Grant.objects.update(revoked_at=None)
    Consent.objects.update(allowed=True)
    Outbox.objects.update(state="pending")
    assert journal.replay(envelope) == journal.replay(envelope) == 1
    assert not Consent.objects.get().allowed and Grant.objects.get().revoked_at
    assert Outbox.objects.get().state == "cancelled"
    assert Withdrawal.objects.count() == Erasure.objects.count() == 1
    with patch("apps.measurement.service.transmit", return_value=True) as transport:
        service.erase(row.pk)
    assert transport.call_args.args == ("erase", {"subject_id": row.pseudonym})
    row.refresh_from_db()
    assert row.state == "complete" and row.completed_at
    with pytest.raises(Unavailable):
        journal.replay(envelope[:-5] + "bad")


def test_journal_rejects_unknown_fields_and_immutable_update():
    c, state = enabled()
    choose(c, state, False)
    with pytest.raises(DatabaseError), transaction.atomic():
        Withdrawal.objects.update(pseudonym="f" * 64)
    payload = {
        "schema_version": 1,
        "kind": "analytics-withdrawals",
        "exported_at": timezone.now().isoformat(),
        "events": [],
        "email": "not-permitted@example.test",
    }
    with pytest.raises(ValueError):
        journal.replay(encrypt(payload, "JOURNAL_KEYS")[1])


@pytest.mark.django_db(transaction=True)
def test_actual_grant_lock_orders_started_send_before_close(account):
    c, state = enabled(account)
    event(c, state)
    row = Outbox.objects.get()
    entered, release = threading.Event(), threading.Event()

    def transport(endpoint, payload):
        entered.set()
        assert release.wait(10)
        return True

    def send():
        close_old_connections()
        try:
            service.deliver(row.pk)
        finally:
            close_old_connections()

    def revoke():
        close_old_connections()
        try:
            close(account.pk, uuid.uuid4())
        finally:
            close_old_connections()

    with (
        patch("apps.measurement.service.transmit", side_effect=transport),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        sender = pool.submit(send)
        assert entered.wait(10)
        closer = pool.submit(revoke)
        time.sleep(0.1)
        assert not closer.done()
        release.set()
        sender.result(timeout=10)
        closer.result(timeout=10)
    assert Erasure.objects.count() == 1 and Grant.objects.get().revoked_at
    assert Outbox.objects.get().state == "delivered"


def test_expiry_and_pending_erasure_not_marked_complete():
    c, state = enabled()
    event(c, state)
    now = timezone.now()
    Grant.objects.update(expires_at=now)
    with patch("apps.measurement.service.timezone.now", return_value=now):
        service.expire()
    assert not Consent.objects.get().allowed and Erasure.objects.get().state == "pending"
    Grant.objects.update(revoked_at=now - timedelta(days=36))
    service.expire()
    assert Grant.objects.exists() and Erasure.objects.get().state == "pending"
