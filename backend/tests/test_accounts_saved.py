import json
import uuid
from unittest.mock import patch

import pytest
from allauth.account.models import EmailAddress, EmailConfirmationHMAC
from cryptography.fernet import Fernet
from discovery_examples import selected
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import Client, override_settings
from redis.exceptions import ConnectionError as RedisConnectionError
from test_discovery_api import discovery as discovery

from apps.accounts.models import Preference, Watch
from apps.checks.crypto import decrypt
from apps.checks.limits import Unavailable
from apps.checks.models import SavedCheck, SaveReceipt

pytestmark = pytest.mark.django_db
PASSWORD = "Synthetic-password-123"


@pytest.fixture
def account():
    user = get_user_model().objects.create_user("account@example.test", PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, primary=True, verified=True)
    return user


def client_for(user):
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    response = client.get("/api/v1/preferences/")
    assert response.status_code == 200
    return client, response.json()["csrf_token"]


def send(client, csrf, path, data=None, method="post", **headers):
    with patch("apps.accounts.api.rate_limit"):
        return getattr(client, method)(
            path,
            data=json.dumps(data if data is not None else {}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
            **headers,
        )


def case_values(discovery):
    case, _, company, category, _, _, revision = discovery
    return {
        "flow": "case",
        "case_id": str(case.pk),
        "definition_version": str(revision.pk),
        "mode": "check",
        "answers": {
            "contract": True,
            "product": "alpha",
            "services": ["account"],
            "since": "2024-01-01",
        },
    }


def save(client, csrf, values, key=None):
    return send(
        client, csrf, "/api/v1/saved-checks/", values, HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4())
    )


def test_verified_owner_ciphertext_idempotency_delete_and_foreign_404(account, discovery):
    client, csrf = client_for(account)
    values, key = case_values(discovery), str(uuid.uuid4())
    first = save(client, csrf, values, key)
    assert first.status_code == 201, first.content
    body = first.json()
    assert (
        body["status"] == "completed"
        and body["historical"]["result"]["outcome"] == "preliminary_match"
    )
    row = SavedCheck.objects.get()
    assert '"answers"' not in row.ciphertext and "2024-01-01" not in row.ciphertext
    assert decrypt(row.ciphertext)["answers"] == values["answers"]
    assert save(client, csrf, values, key).json()["id"] == body["id"]
    assert SavedCheck.objects.count() == SaveReceipt.objects.count() == 1
    path = f"/api/v1/saved-checks/{row.pk}/"
    other = get_user_model().objects.create_user("other@example.test", PASSWORD)
    EmailAddress.objects.create(user=other, email=other.email, primary=True, verified=True)
    foreign, foreign_csrf = client_for(other)
    assert foreign.get(path).status_code == 404
    assert foreign.get("/api/v1/saved-checks/").json()["results"] == []
    assert (
        send(foreign, foreign_csrf, path, values, "patch", HTTP_IF_MATCH='"1"').status_code == 404
    )
    assert (
        send(
            client, csrf, path, {"owner": "untrusted"}, method="delete", HTTP_IF_MATCH='"1"'
        ).status_code
        == 400
    )
    assert send(client, csrf, path, method="delete", HTTP_IF_MATCH='"1"').status_code == 204
    assert save(client, csrf, values, key).status_code == 409
    assert not SavedCheck.objects.exists()


def test_record_versions_draft_copy_and_forbidden_client_results(account, discovery):
    client, csrf = client_for(account)
    values = case_values(discovery)
    initial = save(client, csrf, values).json()
    path = f"/api/v1/saved-checks/{initial['id']}/"
    changed = {**values, "answers": {"contract": False}}
    result = send(client, csrf, path, changed, "patch", HTTP_IF_MATCH='"1"')
    assert result.status_code == 200 and result["ETag"] == '"2"'
    assert send(client, csrf, path, changed, "patch", HTTP_IF_MATCH='"1"').status_code == 409
    assert send(client, csrf, path, method="delete", HTTP_IF_MATCH='"1"').status_code == 409
    assert (
        send(
            client, csrf, path, {**values, "answers": {}}, "patch", HTTP_IF_MATCH='"2"'
        ).status_code
        == 409
    )
    assert save(client, csrf, {**values, "answers": {}}).json()["status"] == "draft"
    for field in ("owner", "outcome", "estimate", "status"):
        assert save(client, csrf, {**values, field: "untrusted"}).status_code == 400
    assert send(client, csrf, path, changed, "patch").status_code == 400


def test_discovery_complete_and_draft_saved_by_server(account, discovery):
    from apps.checks.discovery_service import Snapshot

    _, _, company, category, *_ = discovery
    snapshot = Snapshot()
    client, csrf = client_for(account)
    values = {
        "flow": "discovery",
        "mode": "check",
        "definition_version": snapshot.version,
        "answers": selected(category.pk, company.pk),
    }
    response = save(client, csrf, values)
    assert response.status_code == 201, response.content
    assert len(response.json()["historical"]["results"]) == 1
    draft = save(client, csrf, {**values, "answers": {}}).json()
    assert draft["status"] == "draft" and draft["historical"]["question"]["id"] == "services"


def test_crypto_rotation_and_missing_or_corrupt_key_are_honest(account, discovery):
    client, csrf = client_for(account)
    row_id = save(client, csrf, case_values(discovery)).json()["id"]
    path = f"/api/v1/saved-checks/{row_id}/"
    from django.conf import settings

    keys = {"new-synthetic": Fernet.generate_key().decode(), **settings.SAVED_CHECK_KEYS}
    with override_settings(SAVED_CHECK_KEYS=keys):
        call_command("rotate_saved_checks")
    with override_settings(SAVED_CHECK_KEYS={"new-synthetic": keys["new-synthetic"]}):
        assert client.get(path).status_code == 200
    with override_settings(SAVED_CHECK_KEYS={}):
        assert client.get(path).status_code == 503
    SavedCheck.objects.filter(pk=row_id).update(ciphertext="corrupt")
    assert client.get(path).status_code == 503


def test_watches_preferences_csrf_unknown_email_and_data_minimization(account, discovery):
    _, _, company, *_ = discovery
    client, csrf = client_for(account)
    path = f"/api/v1/watches/{company.pk}/"
    assert send(client, csrf, path, {}, "put").json()["events"] is False
    assert send(client, csrf, path, {"events": True}, "put").json()["reminders"] is False
    assert Watch.objects.count() == 1
    assert send(client, csrf, "/api/v1/preferences/", {"locale": "en"}, "patch").status_code == 200
    assert Preference.objects.get(user=account).locale == "en"
    assert client.put(path, data="{}", content_type="application/json").status_code == 403
    assert (
        send(client, csrf, path, {}, "put", HTTP_ORIGIN="https://foreign.example.test").status_code
        == 403
    )
    assert send(client, csrf, path, method="delete").status_code == 204
    assert send(client, csrf, path, method="delete").status_code == 204
    assert Client().get("/api/v1/saved-checks/").status_code == 401
    EmailAddress.objects.filter(user=account).update(verified=False)
    assert client.get("/api/v1/saved-checks/").status_code == 403


def test_auth_real_library_signup_verify_login_and_csrf():
    client = Client(enforce_csrf_checks=True)
    assert client.get("/_allauth/browser/v1/config").status_code == 200
    csrf = client.cookies["csrftoken"].value
    path = "/_allauth/browser/v1/auth/signup"
    values = {"email": "SYNTHETIC-AUTH@example.test", "password": PASSWORD}
    assert client.post(path, values, content_type="application/json").status_code == 403
    with patch("apps.accounts.middleware.rate_limit"):
        response = client.post(path, values, content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 401, response.content
    user = get_user_model().objects.get(email="synthetic-auth@example.test")
    assert not user.is_staff and not EmailAddress.objects.get(user=user).verified
    drain_auth()
    assert mail.outbox and "#key=" in mail.outbox[0].body
    key = EmailConfirmationHMAC(EmailAddress.objects.get(user=user)).key
    with patch("apps.accounts.middleware.rate_limit"):
        response = client.post(
            "/_allauth/browser/v1/auth/email/verify",
            {"key": key},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
    assert response.status_code in (200, 401), response.content
    assert EmailAddress.objects.get(user=user).verified
    assert not user.is_staff


def test_staff_password_session_requires_verified_email_and_role(account):
    client, _ = client_for(account)
    assert client.get("/staff/").status_code == 403
    account.is_staff = True
    account.save()
    assert client.get("/staff/").status_code == 200
    assert client.get("/api/v1/preferences/").json()["mfa_enabled"] is False
    EmailAddress.objects.filter(user=account).update(verified=False)
    assert client.get("/staff/").status_code == 302
    for path in (
        "auth/2fa/authenticate",
        "account/authenticators/totp",
        "account/authenticators/recovery-codes",
    ):
        assert client.get("/_allauth/browser/v1/" + path).status_code == 404


def test_counter_failure_no_private_values(account):
    client, csrf = client_for(account)
    with patch(
        "apps.checks.limits.Redis.from_url", side_effect=RedisConnectionError("private counter DSN")
    ):
        result = client.patch(
            "/api/v1/preferences/",
            {"locale": "en"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
    assert result.status_code == 503 and b"DSN" not in result.content


def test_history_rules_changes_confirmed_semantics_and_no_recalculation(account, discovery, editor):
    from test_editorial import publish

    case, draft, *_, original = discovery
    client, csrf = client_for(account)
    values = case_values(discovery)
    saved = save(client, csrf, values).json()
    path = f"/api/v1/saved-checks/{saved['id']}/"
    old = saved["historical"]
    draft.summary_en += " Synthetic revised source."
    draft.save()
    revision = publish((case, draft), editor)
    latest = client.get(path).json()
    assert latest["historical"] == old and latest["current"]["changed"] is True
    assert save(client, csrf, values).status_code == 409
    assert send(client, csrf, path, values, "patch", HTTP_IF_MATCH='"1"').status_code == 409
    proposal = send(client, csrf, path + "recheck/", {}, HTTP_IF_MATCH='"1"')
    assert proposal.status_code == 200, proposal.content
    assert proposal.json()["definition_version"] == str(revision.pk)
    assert proposal.json()["answers"] == values["answers"]
    assert SavedCheck.objects.count() == 1
    draft.summary_de += " Synthetic newer version."
    draft.save()
    publish((case, draft), editor)
    assert (
        send(
            client,
            csrf,
            path + "recheck/",
            {"definition_version": str(revision.pk)},
            HTTP_IF_MATCH='"1"',
        ).status_code
        == 409
    )
    assert client.get(path).json()["historical"] == old


def test_saved_discovery_keeps_every_candidate_and_binds_history_cursor(account, discovery, editor):
    import copy

    from test_editorial import publish

    from apps.cases.models import Case, CaseDraft
    from apps.checks.discovery_service import Snapshot

    case, draft, company, category, *_ = discovery
    for index in range(21):
        clone = Case.objects.create(slug_de=f"clone-{index}", slug_en=f"clone-{index}")
        clone.companies.add(company)
        fields = {
            field.name: copy.deepcopy(getattr(draft, field.name))
            for field in CaseDraft._meta.fields
            if field.name not in {"id", "case", "updated_at"}
        }
        cloned = CaseDraft.objects.create(case=clone, **fields)
        publish((clone, cloned), editor)
    client, csrf = client_for(account)
    values = {
        "flow": "discovery",
        "mode": "check",
        "definition_version": Snapshot().version,
        "answers": selected(category.pk, company.pk),
    }
    first = save(client, csrf, values)
    assert first.status_code == 201, first.content
    body = first.json()
    assert len(body["historical"]["results"]) == 20 and body["historical"]["next"]
    stored = decrypt(SavedCheck.objects.get().ciphertext)
    assert len(stored["responses"]["de"]["results"]) == 22
    second = client.get(
        f"/api/v1/saved-checks/{body['id']}/", {"cursor": body["historical"]["next"]}
    ).json()
    assert len(second["historical"]["results"]) == 2 and second["historical"]["next"] is None
    assert len(body["current"]["candidate_states"]) == 22


def test_auth_reset_non_enumeration_tokens_and_changed_email(account):
    client = Client(enforce_csrf_checks=True)
    client.get("/_allauth/browser/v1/config")

    def auth(path, data):
        with patch("apps.accounts.middleware.rate_limit"):
            return client.post(
                "/_allauth/browser/v1/" + path,
                data,
                content_type="application/json",
                HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
            )

    known = auth("auth/password/request", {"email": account.email})
    unknown = auth("auth/password/request", {"email": "absent@example.test"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()
    drain_auth()
    assert any("#key=" in message.body for message in mail.outbox)
    from allauth.account.forms import default_token_generator
    from allauth.account.utils import user_pk_to_url_str

    token = user_pk_to_url_str(account) + "-" + default_token_generator.make_token(account)
    result = auth("auth/password/reset", {"key": token, "password": PASSWORD + "-new"})
    assert result.status_code in (200, 401), result.content
    account.refresh_from_db()
    assert account.check_password(PASSWORD + "-new")
    assert auth("auth/password/reset", {"key": token, "password": PASSWORD}).status_code == 400
    client.force_login(account)
    client.get("/api/v1/preferences/")
    assert auth("auth/reauthenticate", {"password": PASSWORD + "-new"}).status_code == 200
    requested = auth("account/email", {"email": "replacement@example.test"})
    assert requested.status_code == 200, requested.content
    account.refresh_from_db()
    assert account.email == "account@example.test"
    address = EmailAddress.objects.get(user=account, email="replacement@example.test")
    confirmed = auth("auth/email/verify", {"key": EmailConfirmationHMAC(address).key})
    assert confirmed.status_code in (200, 401), confirmed.content
    account.refresh_from_db()
    assert account.email == "replacement@example.test"


def test_bad_json_size_locale_and_rotation_receipt(account, discovery):
    client, csrf = client_for(account)
    values, key = case_values(discovery), str(uuid.uuid4())
    row = save(client, csrf, values, key).json()
    before = SavedCheck.objects.get()
    from django.conf import settings

    replacement = Fernet.generate_key().decode()
    with override_settings(SAVED_CHECK_KEYS={"rotated": replacement, **settings.SAVED_CHECK_KEYS}):
        call_command("rotate_saved_checks")
    with override_settings(SAVED_CHECK_KEYS={"rotated": replacement}):
        assert save(client, csrf, values, key).json()["id"] == row["id"]
    after = SavedCheck.objects.get()
    assert after.updated_at == before.updated_at and after.record_version == before.record_version
    assert client.get("/api/v1/saved-checks/?locale=ru").status_code == 400
    assert (
        client.post(
            "/api/v1/saved-checks/",
            data="{",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        ).status_code
        == 400
    )
    assert (
        send(
            client, csrf, "/api/v1/preferences/", {"locale": "en", "padding": "x" * 32768}, "patch"
        ).status_code
        == 400
    )


@pytest.mark.django_db(transaction=True)
def test_concurrent_idempotent_create_and_compare_and_swap(account, discovery):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from types import SimpleNamespace

    from django.db import close_old_connections
    from django.http import QueryDict

    from apps.checks.saved_service import Conflict, create, update

    values, key = case_values(discovery), uuid.uuid4()
    barrier = Barrier(2)

    def worker(operation, pk=None):
        close_old_connections()
        request = SimpleNamespace(
            user=get_user_model().objects.get(pk=account.pk),
            query_params=QueryDict(""),
            META={},
            headers={"If-Match": '"1"'},
        )
        barrier.wait(timeout=10)
        try:
            if operation == "create":
                row, created = create(request, values, key)
                return str(row.pk), created
            try:
                return update(request, pk, values).record_version
            except Conflict:
                return "conflict"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, "create") for _ in range(2)]
        results = [future.result(timeout=20) for future in futures]
    assert results[0][0] == results[1][0] and sorted(row[1] for row in results) == [False, True]
    assert SavedCheck.objects.count() == SaveReceipt.objects.count() == 1
    barrier = Barrier(2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker, "update", results[0][0]) for _ in range(2)]
        changed = [future.result(timeout=20) for future in futures]
    assert 2 in changed and "conflict" in changed


def test_password_login_and_expired_confirmations(account):
    from datetime import timedelta

    from django.utils import timezone

    client, _ = client_for(account)

    def auth(path, data, method="post"):
        with patch("apps.accounts.middleware.rate_limit"):
            return getattr(client, method)(
                "/_allauth/browser/v1/" + path,
                data,
                content_type="application/json",
                HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
            )

    assert auth("auth/reauthenticate", {"password": PASSWORD}).status_code == 200
    assert auth("auth/session", {}, "delete").status_code in (200, 401)
    login = auth("auth/login", {"email": account.email, "password": PASSWORD})
    assert login.status_code == 200 and login.json()["meta"]["is_authenticated"]
    address = EmailAddress.objects.get(user=account)
    address.verified = False
    address.save()
    expired = EmailConfirmationHMAC(address)
    with patch(
        "django.core.signing.time.time",
        return_value=timezone.now().timestamp() - timedelta(days=4).total_seconds(),
    ):
        key = expired.key
    assert auth("auth/email/verify", {"key": key}).status_code == 400
    assert not EmailAddress.objects.get(pk=address.pk).verified


def test_saved_estimate_is_server_computed_and_survives_read_without_replay(account, discovery):
    client, csrf = client_for(account)
    values = case_values(discovery)
    values["mode"] = "estimate"
    values["answers"].update(tariff_changed=False, fee="0.335", count=3)
    response = save(client, csrf, values)
    assert response.status_code == 201, response.content
    body = response.json()
    assert body["mode"] == "estimate"
    assert body["historical"]["result"]["estimate"]["amount_minor"] == 101
    path = f"/api/v1/saved-checks/{body['id']}/"
    with patch(
        "apps.checks.saved_service.compute", side_effect=AssertionError("Must not replay on read")
    ):
        assert client.get(path).json()["historical"] == body["historical"]


def test_mail_key_failure_prevents_sensitive_changes_and_has_uniform_safe_errors(account):
    client, csrf = client_for(account)
    with (
        patch("apps.accounts.middleware.rate_limit"),
        patch(
            "apps.accounts.middleware.ring",
            side_effect=Unavailable(),
        ),
    ):
        change = client.post(
            "/_allauth/browser/v1/account/password/change",
            {"current_password": PASSWORD, "new_password": PASSWORD + "-uncommitted"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        known = client.post(
            "/_allauth/browser/v1/auth/password/request",
            {"email": account.email},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        unknown = client.post(
            "/_allauth/browser/v1/auth/password/request",
            {"email": "absent@example.test"},
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
    assert change.status_code == known.status_code == unknown.status_code == 503
    assert known.json() == unknown.json()
    assert b"diagnostic" not in change.content
    account.refresh_from_db()
    assert account.check_password(PASSWORD)


def test_current_material_availability_is_separate_from_check_and_discovery_profile(
    account, discovery, editor
):
    from test_editorial import publish

    from apps.checks.discovery_service import Snapshot

    case, draft, company, category, *_ = discovery
    client, csrf = client_for(account)
    case_row = save(client, csrf, case_values(discovery)).json()
    general = save(
        client,
        csrf,
        {
            "flow": "discovery",
            "mode": "check",
            "definition_version": Snapshot().version,
            "answers": selected(category.pk, company.pk),
        },
    ).json()
    draft.kind, draft.check_definition, draft.discovery_profile = "information", {}, {}
    draft.save()
    publish((case, draft), editor)
    latest = client.get(f"/api/v1/saved-checks/{case_row['id']}/").json()
    assert latest["historical"] == case_row["historical"]
    assert latest["current"]["available"] is True and latest["current"]["check_available"] is False
    assert latest["current"]["changed"] is True and latest["current"]["paths"]
    latest = client.get(f"/api/v1/saved-checks/{general['id']}/").json()
    assert latest["historical"] == general["historical"]
    state = latest["current"]["candidate_states"][str(case.pk)]
    assert (
        state["available"] is True and state["in_discovery"] is False and state["changed"] is True
    )


def drain_auth():
    from apps.notifications.models import Delivery
    from apps.notifications.outbox import attempt

    for pk in Delivery.objects.filter(kind="auth", state="queued").values_list("pk", flat=True):
        from apps.notifications.crypto import decrypt as decode_mail

        row = Delivery.objects.get(pk=pk)
        payload = decode_mail(row.ciphertext)
        attempt(pk)
        row.refresh_from_db()
        assert row.state == "accepted", (row.state, payload.get("purpose"), payload.get("user"))
