import copy
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from auth_helpers import staff_login
from check_examples import definition, estimate_answers, matching_answers
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils.crypto import salted_hmac
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from test_editorial import publish

from apps.cases.editorial import draft_payload, fingerprint, publish_case, withdraw_case
from apps.cases.models import CaseDraft, CaseEvent, CaseRevision, EditorialLog, Publication
from apps.checks.api import CheckView
from apps.checks.limits import RateLimited, rate_limit

pytestmark = pytest.mark.django_db


@pytest.fixture
def interactive(editorial_case, editor):
    case, draft = editorial_case
    draft.kind = "interactive"
    draft.check_definition = definition()
    draft.save()
    revision = publish(editorial_case, editor)
    return case, draft, revision


def start(case):
    client = Client(enforce_csrf_checks=True)
    path = f"/api/v1/cases/{case.pk}/check/"
    response = client.get(path)
    assert response.status_code == 200
    return client, path, response.json()


def submit(client, path, initial, answers, mode="check", **kwargs):
    return client.post(
        path,
        {"definition_version": initial["definition_version"], "mode": mode, "answers": answers},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=initial["csrf_token"],
        **kwargs,
    )


def test_publication_binds_definition_fingerprint_and_immutable_sources(interactive, editor):
    case, draft, revision = interactive
    assert revision.check_definition["source_ids"] == [str(revision.sources.get().pk)]
    original = copy.deepcopy(revision.check_definition)
    token = fingerprint(draft_payload(case, draft))
    draft.check_definition["nodes"][0]["label"]["en"] = "Updated question"
    draft.save()
    with pytest.raises(ValidationError, match="changed"):
        publish_case(case_id=case.pk, actor=editor, expected_fingerprint=token, reason="Test")
    with pytest.raises(IntegrityError), transaction.atomic():
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE cases_caserevision SET check_definition = '{}' WHERE id = %s", [revision.pk]
            )
    revision.refresh_from_db()
    assert revision.check_definition == original
    assert publish((case, draft), editor).number == 2


def test_bad_definition_blocks_publication_and_preview_shows_questions(editorial_case, editor):
    case, draft = editorial_case
    draft.kind = "interactive"
    draft.check_definition = definition()
    draft.check_definition["nodes"][0]["next"] = "contract"
    draft.save()
    with pytest.raises(ValidationError, match="Cycles"):
        publish(editorial_case, editor)
    assert Publication.objects.count() == 0
    client = Client()
    staff_login(client, editor)
    response = client.get(reverse("admin:cases_case_review", args=[case.pk]))
    assert response.status_code == 200
    assert (
        b"Check definition" in response.content
        and b"Did you have the test contract?" in response.content
    )


def test_initial_question_locale_and_no_private_definition(interactive):
    case, _, _ = interactive
    client, path, initial = start(case)
    assert initial["question"]["id"] == "contract" and initial["canonical_answers"] == {}
    assert initial["csrf_token"] and client.cookies["csrftoken"]
    english = client.get(path, {"locale": "en"})
    assert english.json()["question"]["label"] == "Did you have the test contract?"
    assert english["Cache-Control"] == "no-store"
    for private in ("evidence_note", "tests", "on_true", "reviewed_by", "confirmation_key"):
        assert private not in json.dumps(initial)
    assert client.get(path, {"locale": "fr"}).status_code == 400
    assert client.get(path, {"unknown": "x"}).status_code == 400


def test_csrf_is_required_for_anonymous_and_foreign_origin_rejected(interactive):
    case, _, _ = interactive
    client, path, initial = start(case)
    body = {"definition_version": initial["definition_version"], "mode": "check", "answers": {}}
    no_token = client.post(path, body, content_type="application/json")
    assert no_token.status_code == 403 and no_token.json()["code"] == "CSRF_FAILED"
    foreign = submit(client, path, initial, {}, HTTP_ORIGIN="https://foreign.example.test")
    assert foreign.status_code == 403
    assert "foreign.example" not in foreign.content.decode()
    with patch("apps.checks.api.rate_limit"):
        assert (
            submit(client, path, initial, {}, HTTP_ORIGIN=settings.PUBLIC_ORIGIN).status_code == 200
        )


@pytest.mark.parametrize(
    "answers,outcome",
    [
        (matching_answers(), "preliminary_match"),
        ({"contract": False}, "not_match"),
        ({"contract": None}, "insufficient_data"),
    ],
)
def test_outcomes_reasons_and_snapshot_sources(interactive, answers, outcome):
    case, _, _ = interactive
    client, path, initial = start(case)
    with patch("apps.checks.api.rate_limit"):
        response = submit(client, path, initial, answers)
    result = response.json()["result"]
    assert result["outcome"] == outcome
    assert result["reasons"] and result["sources"][0]["publisher"] == "Synthetic source"
    assert result["estimate"] is None


def test_optional_estimate_unknown_pruning_and_translation(interactive):
    case, _, _ = interactive
    client, path, initial = start(case)
    with patch("apps.checks.api.rate_limit"):
        calculated = submit(
            client, path + "?locale=en", initial, estimate_answers(), "estimate"
        ).json()
        assert calculated["result"]["estimate"]["amount_minor"] == 602
        assert len(calculated["questions"]) == 7
        assert calculated["questions"][0]["label"] == "Did you have the test contract?"
        unknown = submit(
            client, path, initial, {**estimate_answers(), "fee": None}, "estimate"
        ).json()
        assert unknown["result"]["estimate"] is None and unknown["result"]["estimate_note"]
        changed = submit(
            client, path, initial, {**estimate_answers(), "tariff_changed": True}, "estimate"
        ).json()
        assert changed["result"]["estimate"] is None and "fee" not in changed["canonical_answers"]
        negative = submit(
            client, path, initial, {**estimate_answers(), "contract": False}, "estimate"
        ).json()
        assert negative["canonical_answers"] == {"contract": False}


def test_answers_not_persisted_or_logged_and_client_results_forbidden(interactive, caplog):
    case, _, _ = interactive
    client, path, initial = start(case)
    models = [
        CaseDraft,
        CaseRevision,
        Publication,
        CaseEvent,
        EditorialLog,
        Session,
        get_user_model(),
    ]
    before = [model.objects.count() for model in models]
    with patch("apps.checks.api.rate_limit"):
        assert submit(client, path, initial, estimate_answers(), "estimate").status_code == 200
        bad = submit(client, path, initial, {"contract": "PRIVATE_PAYLOAD_NEVER_LOG"})
        assert bad.status_code == 400 and "PRIVATE_PAYLOAD" not in bad.content.decode()
        for extra in ("estimate", "outcome", "owner"):
            body = {
                "definition_version": initial["definition_version"],
                "mode": "check",
                "answers": {},
                extra: "PRIVATE_PAYLOAD_NEVER_LOG",
            }
            assert (
                client.post(
                    path,
                    body,
                    content_type="application/json",
                    HTTP_X_CSRFTOKEN=initial["csrf_token"],
                ).status_code
                == 400
            )
    assert [model.objects.count() for model in models] == before
    assert "PRIVATE_PAYLOAD" not in caplog.text


def test_rule_version_withdrawal_and_information_case(interactive, editor, editorial_case):
    case, draft, revision = interactive
    client, path, initial = start(case)
    draft.summary_en += " Updated."
    draft.save()
    new = publish((case, draft), editor)
    with patch("apps.checks.api.rate_limit"):
        response = submit(client, path, initial, matching_answers())
    assert response.status_code == 409 and response.json()["code"] == "RULESET_CHANGED"
    withdraw_case(case_id=case.pk, actor=editor, revision_id=new.pk, reason="Synthetic withdrawal")
    assert client.get(path).status_code == 404
    draft.kind = "information"
    draft.check_definition = {}
    draft.save()
    publish((case, draft), editor)
    assert client.get(path).status_code == 404
    assert Client().get("/api/v1/cases/").json()["results"][0]["check_available"] is False


def test_stale_review_suppresses_matching_and_money_without_closing_proceeding(interactive):
    case, draft, _ = interactive
    client, path, initial = start(case)
    with (
        patch(
            "apps.checks.api.timezone.now", return_value=draft.review_due_at + timedelta(seconds=1)
        ),
        patch("apps.checks.api.rate_limit"),
    ):
        result = submit(client, path, initial, estimate_answers(), "estimate").json()
    assert result["result"]["outcome"] == "insufficient_data"
    assert result["result"]["estimate"] is None
    assert not result["result"]["estimate_available"]
    assert result["result"]["process_status"] == "unknown"
    assert result["result"]["actions"][0]["state"] == "stale"
    assert "fee" not in result["canonical_answers"]


def test_bounded_payload_and_dependency_failures(interactive):
    case, _, _ = interactive
    client, path, initial = start(case)
    with patch("apps.checks.api.rate_limit"):
        assert submit(client, path, initial, {"contract": "x" * 32768}).status_code == 400
        from django.db import OperationalError

        with patch("apps.checks.api.cases", side_effect=OperationalError("PRIVATE DSN")):
            response = client.get(path)
        assert response.status_code == 503 and "PRIVATE" not in response.content.decode()
    with patch(
        "apps.checks.limits.Redis.from_url", side_effect=RedisConnectionError("PRIVATE redis")
    ):
        response = submit(client, path, initial, {})
    assert response.status_code == 503 and "PRIVATE" not in response.content.decode()


def test_unknown_review_metadata_fails_closed(interactive):
    case, _, _ = interactive
    client, path, initial = start(case)
    original = CheckView.load

    def missing_review(view, request, id):
        values = original(view, request, id)
        # Simulate a legacy snapshot lacking review metadata without rewriting sealed history.
        values[1].review_due_at = None
        return values

    with patch.object(CheckView, "load", missing_review), patch("apps.checks.api.rate_limit"):
        state = submit(client, path, initial, estimate_answers(), "estimate").json()
    assert state["result"]["source_freshness"] == "unknown"
    assert state["result"]["outcome"] == "insufficient_data"
    assert state["result"]["estimate"] is None and not state["result"]["estimate_available"]
    assert "fee" not in state["canonical_answers"]


def test_real_valkey_counter_atomic_ttl_and_no_raw_address():
    case_id, address = uuid.uuid4(), "192.0.2.77"
    request = SimpleNamespace(META={"REMOTE_ADDR": address})
    digest = salted_hmac("checks-rate-v1", f"{case_id}:{address}", algorithm="sha256").hexdigest()
    key = "anspruchradar:checks:v1:" + digest
    client = Redis.from_url(settings.CHECK_RATE_LIMIT_URL)
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda _: rate_limit(request, case_id), range(120)))
        assert client.get(key) == b"120" and 0 < client.ttl(key) <= 60
        assert address not in key
        with pytest.raises(RateLimited):
            rate_limit(request, case_id)
    finally:
        client.delete(key)
        client.close()
