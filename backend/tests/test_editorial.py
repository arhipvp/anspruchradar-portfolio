import copy
import os
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

import pytest
from auth_helpers import staff_login
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.cases.editorial import (
    confirm_event,
    draft_payload,
    fingerprint,
    publish_case,
    withdraw_case,
)
from apps.cases.models import (
    Case,
    CaseAction,
    CaseDraft,
    CaseEvent,
    CaseRevision,
    EditorialLog,
    Publication,
    SourceSnapshot,
)
from apps.catalogue.models import Company

pytestmark = pytest.mark.django_db


@pytest.fixture
def editor():
    return get_user_model().objects.create_superuser("editor@example.test", "synthetic-password")


@pytest.fixture
def editorial_case(editor):
    now = timezone.now()
    case = Case.objects.create(slug_de="test-pruefung", slug_en="test-review")
    company = Company(name="Test", slug_de="test", slug_en="test")
    company.save_from_editor(editor)
    case.companies.add(company)
    text = {
        f"{field}_{locale}": f"Synthetic {field} {locale}"
        for field in ["title", "summary", "conditions", "limitations", "next_step"]
        for locale in ["de", "en"]
    }
    draft = CaseDraft.objects.create(
        case=case,
        **text,
        confirmation="confirmed",
        review_due_at=now + timedelta(days=5),
        sources=[
            {
                "publisher": "Synthetic source",
                "url": "https://example.test/evidence/",
                "access": "read",
                "read_at": now.isoformat(),
                "evidence_note": "Human checked; synthetic evidence, not a real claim.",
            }
        ],
        actions=[
            {
                "label_de": "Offizielle Informationen",
                "label_en": "Official information",
                "official_url": "https://example.test/action/",
                "availability": "open",
                "deadlines": [],
            }
        ],
    )
    return case, draft


def publish(editorial_case, editor, **extra):
    case, draft = editorial_case
    return publish_case(
        case_id=case.pk,
        actor=editor,
        expected_fingerprint=fingerprint(draft_payload(case, draft)),
        reason="Checked both languages and source evidence.",
        **extra,
    )


def event_values(revision):
    return {
        "revision_id": revision.pk,
        "confirmation_key": uuid.uuid4(),
        "reason": "Human-confirmed event; synthetic test.",
        "title_de": "Geprüfte Teständerung",
        "title_en": "Checked test update",
        "summary_de": "Nur Testdaten.",
        "summary_en": "Test data only.",
        "event_date": timezone.localdate(),
    }


def test_publication_snapshot_idempotency_and_correction(editorial_case, editor, mailoutbox):
    case, draft = editorial_case
    old = publish(editorial_case, editor)
    assert publish(editorial_case, editor).pk == old.pk
    assert Publication.objects.count() == EditorialLog.objects.count() == 1
    assert CaseEvent.objects.count() == 0
    assert mailoutbox == []
    assert old.sources.get().publisher == "Synthetic source"
    assert old.catalogue_snapshot["companies"][0]["name"] == "Test"
    old.sources.get().source.__class__.objects.filter(case=case).update(
        publisher="Edited reference"
    )
    draft.summary_en = "Corrected translation."
    draft.save()
    new = publish(editorial_case, editor)
    assert new.number == 2
    old.refresh_from_db()
    assert old.summary_en == "Synthetic summary en"
    assert old.sources.get().publisher == "Synthetic source"
    assert case.revisions.count() == 2


@pytest.mark.parametrize(
    "field,value",
    [
        ("title_en", " "),
        ("conditions_de", ""),
        ("limitations_en", ""),
        ("confirmation", "unverified"),
        ("kind", "interactive"),
        ("sources", []),
        ("review_due_at", None),
    ],
)
def test_incomplete_or_unimplemented_drafts_cannot_publish(editorial_case, editor, field, value):
    _, draft = editorial_case
    setattr(draft, field, value)
    draft.save()
    with pytest.raises(ValidationError):
        publish(editorial_case, editor)
    assert Publication.objects.count() == CaseRevision.objects.count() == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"access": "unchecked"},
        {"access": "conflict"},
        {"read_at": None},
        {"read_at": "2099-01-01T00:00:00Z"},
        {"read_at": "2020-01-01T00:00:00Z"},
        {"url": "javascript:alert(1)"},
        {"url": "https://user:secret@example.test/"},
        {"unexpected_private_field": "not accepted"},
    ],
)
def test_evidence_reading_access_and_input_validation(editorial_case, editor, changes):
    _, draft = editorial_case
    draft.sources[0].update(changes)
    draft.save()
    with pytest.raises(ValidationError):
        publish(editorial_case, editor)


def test_deadline_precision_reference_freshness_and_closed_action(editorial_case, editor):
    _, draft = editorial_case
    draft.actions[0]["deadlines"] = [
        {
            "source_index": 0,
            "precision": "date",
            "date": str(timezone.localdate() + timedelta(days=3)),
            "confirmation": "confirmed",
            "timezone": "Europe/Berlin",
        }
    ]
    draft.save()
    with pytest.raises(ValidationError, match="within 1 day"):
        publish(editorial_case, editor)
    draft.review_due_at = timezone.now() + timedelta(hours=12)
    draft.save()
    first = publish(editorial_case, editor)
    assert first.actions.get().deadlines.get().instant is None
    draft.actions[0]["deadlines"][0]["date"] = "2024-02-29"
    draft.save()
    with pytest.raises(ValidationError, match="expired"):
        publish(editorial_case, editor)
    draft.actions[0]["availability"] = "closed"
    draft.save()
    second = publish(editorial_case, editor)
    assert second.actions.get().availability == "closed"
    assert second.process_status == "unknown"


def test_preview_fingerprint_protects_changed_draft_and_relations(editorial_case, editor):
    case, draft = editorial_case
    token = fingerprint(draft_payload(case, draft))
    company = case.companies.get()
    company.name = "Changed catalogue"
    company.save()
    with pytest.raises(ValidationError, match="changed"):
        publish_case(case_id=case.pk, actor=editor, expected_fingerprint=token, reason="Checked")


def test_failure_rolls_back_whole_publication(editorial_case, editor):
    with patch(
        "apps.cases.editorial.EditorialLog.objects.create", side_effect=IntegrityError("test")
    ):
        with pytest.raises(IntegrityError):
            publish(editorial_case, editor)
    case, _ = editorial_case
    case.refresh_from_db()
    assert case.current_revision_id is None
    assert (
        Publication.objects.count()
        == CaseRevision.objects.count()
        == SourceSnapshot.objects.count()
        == 0
    )


def test_published_aggregate_cannot_be_extended_or_audit_rewritten(editorial_case, editor):
    current = publish(editorial_case, editor)
    with pytest.raises(IntegrityError), transaction.atomic():
        CaseAction.objects.create(revision=current, label_de="Late", label_en="Late")
    source = current.sources.get()
    with pytest.raises(IntegrityError), transaction.atomic():
        SourceSnapshot.objects.create(
            revision=current,
            source=source.source,
            url="https://example.test/late/",
        )
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM cases_publication WHERE revision_id = %s", [current.pk])


def test_separate_event_retries_changes_and_withdrawal(editorial_case, editor, mailoutbox):
    case, draft = editorial_case
    first = publish(editorial_case, editor)
    values = event_values(first)
    event = confirm_event(case_id=case.pk, actor=editor, **values)
    assert confirm_event(case_id=case.pk, actor=editor, **values).pk == event.pk
    different = {**values, "title_en": "Other"}
    with pytest.raises(ValidationError, match="another event"):
        confirm_event(case_id=case.pk, actor=editor, **different)
    draft.summary_en = "Changed"
    draft.save()
    second = publish(editorial_case, editor)
    with pytest.raises(ValidationError, match="changed"):
        confirm_event(case_id=case.pk, actor=editor, **event_values(first))
    for _ in range(2):
        withdraw_case(
            case_id=case.pk, actor=editor, revision_id=second.pk, reason="Correction required"
        )
    assert case.editorial_logs.filter(kind="withdraw").count() == 1
    with pytest.raises(ValidationError, match="withdrawn"):
        confirm_event(case_id=case.pk, actor=editor, **event_values(second))
    assert CaseEvent.objects.count() == 1
    assert mailoutbox == []


def test_event_failure_rolls_back_and_stale_revision_cannot_confirm(editorial_case, editor):
    case, draft = editorial_case
    revision = publish(editorial_case, editor)
    with patch(
        "apps.cases.editorial.EditorialLog.objects.create", side_effect=IntegrityError("test")
    ):
        with pytest.raises(IntegrityError):
            confirm_event(case_id=case.pk, actor=editor, **event_values(revision))
    assert CaseEvent.objects.count() == 0
    with patch(
        "apps.cases.editorial.timezone.now", return_value=draft.review_due_at + timedelta(seconds=1)
    ):
        with pytest.raises(ValidationError, match="outdated"):
            confirm_event(case_id=case.pk, actor=editor, **event_values(revision))


def test_production_does_not_mount_staff_or_static_routes():
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.production",
        "DJANGO_SECRET_KEY": "synthetic-test-configuration-not-a-production-secret-0123456789",
        "DATABASE_URL": "postgresql://local:local@db/anspruchradar",
        "PUBLIC_ORIGIN": "https://example.test",
        "DJANGO_ALLOWED_HOSTS": "example.test",
    }
    code = """
import django
django.setup()
from django.conf import settings
from django.urls import Resolver404, resolve
assert not settings.ENABLE_LOCAL_STAFF
for path in ['/staff/', '/static/admin/css/base.css']:
    try:
        resolve(path)
    except Resolver404:
        pass
    else:
        raise AssertionError(path)
print('staff-disabled')
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "staff-disabled"


def test_nonstaff_and_staff_without_publication_permission(editorial_case):
    for staff in (False, True):
        actor = get_user_model().objects.create_user(f"{staff}@example.test", is_staff=staff)
        with pytest.raises(PermissionDenied):
            publish(editorial_case, actor)


def test_admin_preview_is_escaped_private_and_non_mutating(editorial_case, editor):
    case, draft = editorial_case
    draft.title_en = '<script>alert("no")</script>'
    draft.sources[0]["url"] = "javascript:alert(1)"
    draft.save()
    url = reverse("admin:cases_case_review", args=[case.pk])
    client = Client()
    assert client.get(url).status_code == 302
    staff_login(client, editor)
    response = client.get(url)
    assert response.status_code == 200
    assert b"&lt;script&gt;" in response.content
    assert b'<script>alert("no")</script>' not in response.content
    assert b'href="javascript:' not in response.content
    assert "no-cache" in response["Cache-Control"]
    assert response["X-Robots-Tag"] == "noindex, nofollow"
    assert Publication.objects.count() == 0
    # The ordinary change form must remain accessible beside the custom workflow.
    assert client.get(reverse("admin:cases_case_change", args=[case.pk])).status_code == 200


def test_admin_csrf_explicit_confirmation_and_permissions(editorial_case, editor):
    case, draft = editorial_case
    preview = reverse("admin:cases_case_review", args=[case.pk])
    publish_url = reverse("admin:cases_case_confirm", args=[case.pk, "publish"])
    client = Client(enforce_csrf_checks=True)
    staff_login(client, editor)
    payload = {
        "publish-expected_fingerprint": fingerprint(draft_payload(case, draft)),
        "publish-reason": "Checked",
    }
    assert client.post(publish_url, payload).status_code == 403
    client.get(preview)
    payload["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
    assert client.post(publish_url, payload).status_code == 400
    assert Publication.objects.count() == 0
    payload["publish-confirm"] = "on"
    assert client.post(publish_url, payload).status_code == 302
    assert client.post(publish_url, payload).status_code == 302
    assert Publication.objects.count() == 1
    viewer = get_user_model().objects.create_user("staff@example.test", is_staff=True)
    viewer.user_permissions.add(Permission.objects.get(codename="change_case"))
    staff_login(client, viewer)
    assert client.post(publish_url, payload).status_code == 403


@pytest.mark.django_db(transaction=True)
def test_concurrent_confirmations_create_one_publication(editorial_case, editor):
    case, draft = editorial_case
    token = fingerprint(draft_payload(case, draft))

    def run(_):
        close_old_connections()
        try:
            return publish_case(
                case_id=case.pk,
                actor=get_user_model().objects.get(pk=editor.pk),
                expected_fingerprint=token,
                reason="Concurrent synthetic test",
            ).pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert results[0] == results[1]
    assert Publication.objects.count() == CaseRevision.objects.count() == 1


def test_structured_draft_unknown_fields_and_bounds(editorial_case, editor):
    _, draft = editorial_case
    draft.sources = copy.deepcopy(draft.sources) * 21
    draft.save()
    with pytest.raises(ValidationError, match="20"):
        publish(editorial_case, editor)
