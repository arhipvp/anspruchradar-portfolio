import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.test import Client, override_settings
from django.utils import timezone
from redis.exceptions import ConnectionError as RedisConnectionError
from test_editorial import editor as editor
from test_editorial import editorial_case as editorial_case
from test_editorial import publish

from apps.catalogue.seo import candidate_entries, company_eligible
from apps.editorial_signals.admin import SignalAdmin
from apps.editorial_signals.crypto import decrypt
from apps.editorial_signals.models import Signal
from apps.privacy.tasks import sweep

pytestmark = pytest.mark.django_db


def anonymous():
    client = Client(enforce_csrf_checks=True, REMOTE_ADDR="synthetic-" + uuid.uuid4().hex)
    response = client.get("/api/v1/editorial-signals/")
    assert response.status_code == 200
    return client, response.json()["csrf_token"]


def post(client, csrf, value, key=None, **headers):
    return client.post(
        "/api/v1/editorial-signals/?locale=en",
        json.dumps(value),
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf,
        HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()),
        **headers,
    )


def test_signal_is_encrypted_idempotent_private_and_never_fetched():
    client, csrf = anonymous()
    value = {"url": "https://example.test/new-source/", "description": "<script>synthetic</script>"}
    key = str(uuid.uuid4())
    with patch(
        "urllib.request.urlopen", side_effect=AssertionError("Intake must never fetch URLs")
    ):
        assert post(client, csrf, value, key).status_code == 202
        assert post(client, csrf, value, key).status_code == 202
    assert Signal.objects.count() == 1
    row = Signal.objects.get()
    assert "synthetic" not in row.ciphertext and decrypt(row.ciphertext) == value
    from django.contrib import admin

    content = str(SignalAdmin(Signal, admin.site).content(row))
    assert "<script>" not in content and "&lt;script&gt;" in content
    assert post(client, csrf, {**value, "description": "different"}, key).status_code == 409
    assert value["description"].encode() not in client.get("/api/v1/editorial-signals/").content
    assert client.get(f"/api/v1/editorial-signals/{row.pk}/").status_code == 404


def test_editorial_signal_requires_verified_staff_and_model_permission():
    from auth_helpers import staff_login
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.urls import reverse

    client, csrf = anonymous()
    assert (
        post(
            client,
            csrf,
            {"url": "https://example.test/", "description": "Synthetic private report"},
        ).status_code
        == 202
    )
    row = Signal.objects.get()
    path = reverse("admin:editorial_signals_signal_change", args=[row.pk])
    assert client.get(path).status_code == 302
    staff = get_user_model().objects.create_user(
        "signal-staff@example.test", "Synthetic-123", is_staff=True
    )
    client.force_login(staff)
    assert client.get(path).status_code in {302, 403}
    staff_login(client, staff)
    assert client.get(path).status_code == 403
    staff.user_permissions.add(Permission.objects.get(codename="view_signal"))
    assert b"Synthetic private report" in client.get(path).content
    assert client.post(path, {"state": "closed"}).status_code == 403


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,test",
        "https://user:secret@example.test/",
        "file:///private",
    ],
)
def test_signal_rejects_unsafe_links(url):
    client, csrf = anonymous()
    assert post(client, csrf, {"url": url, "description": "synthetic"}).status_code == 400
    assert not Signal.objects.exists()


def test_signal_csrf_origin_size_quota_and_counter_failure():
    client, csrf = anonymous()
    value = {"url": "https://example.test/", "description": "synthetic"}
    assert post(client, "", value).status_code == 403
    assert post(client, csrf, value, HTTP_ORIGIN="https://other.test").status_code == 403
    assert post(client, csrf, {**value, "description": "x" * 33000}).status_code == 400
    for _ in range(5):
        assert post(client, csrf, value).status_code == 202
    response = post(client, csrf, value)
    assert response.status_code == 429 and response["Retry-After"] == "600"
    with patch("apps.checks.limits.Redis.from_url", side_effect=RedisConnectionError):
        assert post(client, csrf, value).status_code == 503
    assert Signal.objects.count() == 5


def test_signal_key_failure_closed_gate_rotation_and_retention():
    client, csrf = anonymous()
    value = {"url": "https://example.test/", "description": "synthetic"}
    with override_settings(SIGNAL_KEYS={}):
        assert post(client, csrf, value).status_code == 503
    assert not Signal.objects.exists()
    assert post(client, csrf, value).status_code == 202
    row = Signal.objects.get()
    from cryptography.fernet import Fernet
    from django.conf import settings

    with override_settings(
        SIGNAL_KEYS={"new": Fernet.generate_key().decode(), **settings.SIGNAL_KEYS}
    ):
        call_command("rotate_editorial_signals")
        row.refresh_from_db()
        assert row.key_id == "new" and decrypt(row.ciphertext) == value
    row.state = "closed"
    row.closed_at = timezone.now() - timedelta(days=91)
    row.save()
    sweep()
    assert not Signal.objects.exists()
    with override_settings(ENABLE_EDITORIAL_SIGNALS=False):
        assert client.get("/api/v1/editorial-signals/").status_code == 404


def test_seo_permission_is_snapshot_bound_and_global_gate_stays_closed(editorial_case, editor):
    case, draft = editorial_case
    first = publish(editorial_case, editor)
    assert not first.indexing_approved and candidate_entries() == []
    draft.indexing_approved = True
    draft.save()
    second = publish(editorial_case, editor)
    assert second.indexing_approved and not first.indexing_approved
    case.refresh_from_db()
    company = case.companies.first()
    company.indexing_approved = True
    company.description_de = company.description_en = "Synthetic standalone company explanation"
    company.save_from_editor(editor)
    assert company_eligible(company)
    assert len(candidate_entries()) == 6
    assert [path for path, _ in candidate_entries()[:2]] == ["/de/", "/en/"]
    client = Client()
    assert b"<url>" not in client.get("/sitemap.xml").content
    assert client.get(f"/api/v1/cases/{case.pk}/").json()["indexing_allowed"] is False
    with override_settings(PUBLIC_INDEXING_ENABLED=True):
        response = client.get("/sitemap.xml")
        assert response.status_code == 200 and response.content.count(b"<url>") == 6
        assert b"example.test/evidence" not in response.content
        assert client.get("/sitemap.xml").content == response.content
    empty = type(company).objects.create(
        name="Empty synthetic",
        slug_de="empty-seo",
        slug_en="empty-seo",
        description_de="Synthetic",
        description_en="Synthetic",
        indexing_approved=True,
    )
    empty.save_from_editor(editor)
    assert not company_eligible(empty)
