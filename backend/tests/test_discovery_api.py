import copy
import json
import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from auth_helpers import staff_login
from discovery_examples import definition, interactive, profile, selected
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, connection, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import salted_hmac
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from test_editorial import publish

from apps.cases.editorial import withdraw_case
from apps.cases.models import Case, CaseDraft, CaseRevision, EditorialLog, Publication
from apps.catalogue.models import Category, Company, CompanyAlias, LegalEntity, Product
from apps.checks.discovery_editorial import definition_fingerprint, publish_discovery
from apps.checks.limits import RateLimited, rate_limit
from apps.checks.models import DiscoveryDraft, DiscoveryPublication, DiscoveryRevision

pytestmark = pytest.mark.django_db


def test_disposable_browser_fixtures_publish_and_retain_distinct_limitations(monkeypatch):
    from catalogue_seed import seed
    from checks_seed import seed_checks
    from discovery_seed import seed_discovery

    from apps.checks.discovery_service import Snapshot

    monkeypatch.setenv("CATALOGUE_QA", "isolated-synthetic-only")
    monkeypatch.setenv("DISCOVERY_QA_PROJECT", "anspruchradar-discovery-qa")
    seed()
    seed_checks()
    seed_discovery()
    snapshot = Snapshot()
    company = Company.objects.get(slug_en="finder-brand")
    service = snapshot.services[0]["id"]
    # Missing service classification is unknown, not evidence of a mismatch.
    unclassified = Company.objects.get(slug_en="mueller-example")
    assert str(unclassified.pk) in snapshot.company_ids([service])
    answers = {
        **selected(service, company.pk),
        **{f"extra_{index}": True for index in range(6)},
    }
    state = snapshot.evaluate(answers)
    assert state["question"] is None and len(state["visited_question_ids"]) == 12
    rows = snapshot.candidates(state["canonical_answers"], "en")
    assert len(rows) == 5
    assert {row["source_freshness"] for row in rows} == {"fresh", "stale"}
    assert sum(not row["check_available"] for row in rows) == 1
    closed = next(row for row in rows if row["title"].endswith("closed"))
    assert closed["process_status"] == "ongoing" and closed["actions"][0]["state"] == "closed"


@pytest.fixture
def discovery(editorial_case, editor):
    case, draft = editorial_case
    company = case.companies.get()
    category = Category.objects.create(
        name="Synthetic banking", slug="synthetic-bank", name_de="Testbank", name_en="Test bank"
    )
    company.categories.add(category)
    other = Company(name="Company without cases", slug_de="ohne-fall", slug_en="without-case")
    other.save_from_editor(editor)
    other.categories.add(category)
    CompanyAlias.objects.create(company=company, name="Müller Synthetic")
    bank = DiscoveryDraft.objects.create(definition=definition(category.pk, company.pk, other.pk))
    revision = publish_discovery(
        actor=editor,
        expected_fingerprint=definition_fingerprint(bank.definition),
        reason="Synthetic definition reviewed in DE/EN",
    )
    draft.kind = "interactive"
    draft.check_definition = interactive(company.pk)
    draft.discovery_profile = profile(category.pk, company.pk)
    draft.save()
    current = publish((case, draft), editor)
    return case, draft, company, category, other, revision, current


def start():
    client = Client(enforce_csrf_checks=True)
    initial = client.get("/api/v1/discovery/")
    assert initial.status_code == 200
    return client, initial.json()


def send(client, initial, answers, *, endpoint="", locale="de", **extra):
    return client.post(
        f"/api/v1/discovery/{endpoint}?locale={locale}",
        {"definition_version": initial["definition_version"], "answers": answers, **extra},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=initial["csrf_token"],
    )


def test_atomic_profile_fingerprint_seals_and_definition_history(discovery, editor):
    case, draft, company, category, other, bank_revision, revision = discovery
    assert revision.discovery_profile["source_ids"] == [str(revision.sources.get().pk)]
    assert "has_contract" in revision.discovery_profile["question_specs"]
    for table, key in (
        ("checks_discoveryrevision", bank_revision.pk),
        ("checks_discoverypublication", bank_revision.publication.pk),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(f"DELETE FROM {table} WHERE id=%s", [key])
    bank = DiscoveryDraft.objects.get()
    original = copy.deepcopy(bank.definition)
    bank.definition["nodes"][3]["semantic"]["version"] += 1
    bank.save()
    with pytest.raises(ValidationError, match="version|domain|meaning"):
        publish_discovery(
            actor=editor,
            expected_fingerprint=definition_fingerprint(bank.definition),
            reason="Synthetic invalidation",
        )
    assert DiscoveryRevision.objects.count() == DiscoveryPublication.objects.count() == 1
    bank.definition = copy.deepcopy(original)
    bank.definition["nodes"][3]["label"]["en"] += " Updated label."
    bank.save()
    new = publish_discovery(
        actor=editor,
        expected_fingerprint=definition_fingerprint(bank.definition),
        reason="Reviewed translated label",
    )
    assert new.number == 2 and bank_revision.definition == original
    assert (
        publish_discovery(
            actor=editor,
            expected_fingerprint=definition_fingerprint(bank.definition),
            reason="Repeated confirmation",
        ).pk
        == new.pk
    )
    client = Client()
    staff_login(client, editor)
    preview = client.get(reverse("admin:checks_discovery_review", args=[1]))
    assert preview.status_code == 200 and b"Questions, branches" in preview.content
    case_preview = client.get(reverse("admin:cases_case_review", args=[case.pk]))
    assert b"Discovery profile" in case_preview.content


def test_preview_fingerprint_permissions_and_unsealed_pointer(discovery, editor):
    bank = DiscoveryDraft.objects.get()
    token = definition_fingerprint(bank.definition)
    bank.definition["nodes"][0]["help"]["en"] += " Updated."
    bank.save()
    with pytest.raises(ValidationError, match="changed"):
        publish_discovery(actor=editor, expected_fingerprint=token, reason="Old preview")
    guest = get_user_model().objects.create_user("guest@example.test", "synthetic")
    with pytest.raises(PermissionDenied):
        publish_discovery(
            actor=guest,
            expected_fingerprint=definition_fingerprint(bank.definition),
            reason="No permission",
        )
    row = DiscoveryRevision.objects.create(number=2, definition=bank.definition)
    with pytest.raises(IntegrityError), transaction.atomic():
        DiscoveryDraft.objects.filter(pk=1).update(current_revision=row)


def test_unknown_and_matching_candidate_no_private_dto_or_aggregate_outcome(discovery):
    case, _, company, category, *_ = discovery
    client, initial = start()
    assert initial["question"]["id"] == "services" and initial["csrf_token"]
    assert client.cookies["csrftoken"] and len(initial["definition_version"]) == 64
    assert client.get("/api/v1/discovery/?locale=fr").status_code == 400
    assert client.get("/api/v1/discovery/?q=x").status_code == 400
    with patch("apps.checks.discovery_api.rate_limit"):
        result = send(client, initial, selected(category.pk, company.pk), locale="en")
        candidate = result.json()["results"][0]
        assert candidate["id"] == str(case.pk) and candidate["selection_state"] == "criteria_match"
        assert candidate["reasons"][1]["sources"][0]["publisher"] == "Synthetic source"
        unknown = send(
            client, initial, {"services": None, "companies": None, "has_contract": None}
        ).json()
        assert unknown["results"][0]["selection_state"] == "needs_clarification"
        assert send(client, initial, {"services": []}).json()["results"] == []
        assert send(
            client,
            initial,
            {"services": [str(category.pk)], "companies": [], "has_contract": "pruned invalid"},
        ).json()["canonical_answers"] == {"services": [str(category.pk)], "companies": []}
        assert (
            send(
                client, initial, {"services": None, "companies": None, "has_contract": False}
            ).json()["results"]
            == []
        )
    text = json.dumps(result.json())
    for private in (
        "evidence_note",
        "actor",
        "question_specs",
        "source_ids",
        "confirmation_key",
        "prefill",
        "fingerprint",
        "estimate",
        '"outcome"',
    ):
        assert private not in text
    assert result["Cache-Control"] == "no-store"


def test_options_unicode_alias_pagination_scope_and_company_without_case(discovery):
    _, _, company, category, other, *_ = discovery
    client, initial = start()
    answers = {"services": [str(category.pk)]}
    with patch("apps.checks.discovery_api.rate_limit"):
        found = send(
            client, initial, answers, endpoint="options/", question_id="companies", q="Mu\u0308ller"
        ).json()
        assert [row["value"] for row in found["results"]] == [str(company.pk)]
        assert (
            send(
                client, initial, answers, endpoint="options/", question_id="companies", q="Mueller"
            ).json()["results"]
            == []
        )
        first = send(
            client, initial, answers, endpoint="options/", question_id="companies", limit=1
        ).json()
        second = send(
            client,
            initial,
            answers,
            endpoint="options/",
            question_id="companies",
            limit=1,
            cursor=first["next"],
        ).json()
        assert {first["results"][0]["value"], second["results"][0]["value"]} == {
            str(company.pk),
            str(other.pk),
        }
        # Selecting a row does not invalidate pagination for the same service scope.
        assert (
            send(
                client,
                initial,
                {**answers, "companies": [first["results"][0]["value"]]},
                endpoint="options/",
                question_id="companies",
                limit=1,
                cursor=first["next"],
            ).json()["results"]
            == second["results"]
        )
        assert (
            send(
                client,
                initial,
                answers,
                endpoint="options/",
                question_id="companies",
                limit=2,
                cursor=first["next"],
            ).status_code
            == 400
        )
        assert (
            send(client, initial, {}, endpoint="options/", question_id="companies").status_code
            == 400
        )
        empty = send(client, initial, {**answers, "companies": [str(other.pk)]}).json()
        assert empty["state"] == "complete" and empty["results"] == [] and empty["catalogue_notice"]


def test_handoff_exact_semantics_and_normal_case_engine_replay(discovery, editor):
    case, draft, company, category, _, _, revision = discovery
    client, initial = start()
    answers = selected(category.pk, company.pk)
    with patch("apps.checks.discovery_api.rate_limit"), patch("apps.checks.api.rate_limit"):
        body = send(
            client,
            initial,
            answers,
            endpoint="handoff/",
            case_id=str(case.pk),
            case_definition_version=str(revision.pk),
            locale="en",
        ).json()
        proposed = {row["question_id"]: row["value"] for row in body["proposals"]}
        assert proposed == {
            "contract": True,
            "product": "alpha",
            "services": ["account"],
            "since": "2024-01-01",
        }
        target = client.get(f"/api/v1/cases/{case.pk}/check/").json()
        response = client.post(
            f"/api/v1/cases/{case.pk}/check/",
            {
                "definition_version": target["definition_version"],
                "mode": "check",
                "answers": proposed,
            },
            content_type="application/json",
            HTTP_X_CSRFTOKEN=target["csrf_token"],
        )
        assert response.json()["result"]["outcome"] == "preliminary_match"
        partial = send(
            client,
            initial,
            {"services": None, "companies": None, "has_contract": None},
            endpoint="handoff/",
            case_id=str(case.pk),
            case_definition_version=str(revision.pk),
        ).json()
        assert partial["proposals"][0]["value"] is None and len(partial["proposals"]) == 1
        assert (
            send(
                client,
                initial,
                {"services": []},
                endpoint="handoff/",
                case_id=str(case.pk),
                case_definition_version=str(revision.pk),
            ).status_code
            == 404
        )
        assert (
            send(
                client,
                initial,
                answers,
                endpoint="handoff/",
                case_id=str(case.pk),
                case_definition_version=str(uuid.uuid4()),
            ).status_code
            == 409
        )
    # A narrower target range is re-asked rather than copied.
    next(node for node in draft.check_definition["nodes"] if node["id"] == "since")["max"] = (
        "2025-12-31"
    )
    draft.save()
    newer = publish((case, draft), editor)
    client, fresh = start()
    with patch("apps.checks.discovery_api.rate_limit"):
        restricted = send(
            client,
            fresh,
            {**answers, "since": "2028-01-01"},
            endpoint="handoff/",
            case_id=str(case.pk),
            case_definition_version=str(newer.pk),
        ).json()
    assert "since" not in {row["question_id"] for row in restricted["proposals"]}


def test_csrf_version_400_404_and_guest_state_not_saved(discovery, editor, caplog):
    case, draft, company, category, _, _, revision = discovery
    client, initial = start()
    body = {"definition_version": initial["definition_version"], "answers": {}}
    assert (
        client.post("/api/v1/discovery/", body, content_type="application/json").status_code == 403
    )
    assert (
        client.post(
            "/api/v1/discovery/",
            body,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=initial["csrf_token"],
            HTTP_ORIGIN="https://foreign.example.test",
        ).status_code
        == 403
    )
    models = [
        DiscoveryDraft,
        DiscoveryRevision,
        DiscoveryPublication,
        CaseDraft,
        CaseRevision,
        Publication,
        EditorialLog,
        Session,
        get_user_model(),
    ]
    before = [model.objects.count() for model in models]
    with patch("apps.checks.discovery_api.rate_limit"):
        for extra in (
            {"outcome": "PRIVATE_PAYLOAD"},
            {"estimate": 100},
            {"owner": "PRIVATE_PAYLOAD"},
        ):
            assert send(client, initial, {}, **extra).status_code == 400
        assert send(client, initial, {"unknown_id": "PRIVATE_PAYLOAD"}).status_code == 400
        assert send(client, initial, {"has_contract": "x" * 32768}).status_code == 400
        assert send(client, initial, selected(category.pk, company.pk)).status_code == 200
    assert [model.objects.count() for model in models] == before
    assert "PRIVATE_PAYLOAD" not in caplog.text
    draft.summary_en += " Updated."
    draft.save()
    new = publish((case, draft), editor)
    with patch("apps.checks.discovery_api.rate_limit"):
        assert send(client, initial, selected(category.pk, company.pk)).status_code == 409
    withdraw_case(case_id=case.pk, actor=editor, revision_id=new.pk, reason="Synthetic withdrawal")
    client, fresh = start()
    with patch("apps.checks.discovery_api.rate_limit"):
        assert send(client, fresh, selected(category.pk, company.pk)).json()["results"] == []


def test_stale_and_closed_action_remain_candidates_and_failure_is_not_empty(discovery):
    _, draft, company, category, *_ = discovery
    client, initial = start()
    with (
        patch("apps.checks.discovery_api.rate_limit"),
        patch(
            "apps.catalogue.public_api.timezone.now",
            return_value=draft.review_due_at + timedelta(seconds=1),
        ),
    ):
        row = send(client, initial, selected(category.pk, company.pk)).json()["results"][0]
        assert row["source_freshness"] == "stale" and row["actions"][0]["official_url"] is None
    with patch("apps.checks.discovery_api.Snapshot", side_effect=OperationalError("PRIVATE DSN")):
        response = client.get("/api/v1/discovery/")
        assert response.status_code == 503 and "PRIVATE" not in response.content.decode()
    with patch(
        "apps.checks.limits.Redis.from_url", side_effect=RedisConnectionError("PRIVATE redis")
    ):
        response = send(client, initial, {})
        assert response.status_code == 503 and "PRIVATE" not in response.content.decode()


def test_empty_definition_and_programmatic_unprofiled_publication(editorial_case, editor):
    publish(editorial_case, editor)
    client, initial = start()
    assert not initial["configured"] and initial["state"] == "complete" and initial["results"] == []
    with patch("apps.checks.discovery_api.rate_limit"):
        assert send(client, initial, {}).json()["results"] == []


def test_real_discovery_rate_namespace_120_and_no_raw_ip():
    from django.conf import settings

    address = "192.0.2." + str(uuid.uuid4().int % 250 + 1)
    request = type("Request", (), {"META": {"REMOTE_ADDR": address}})()
    token = salted_hmac("discovery-rate-v1", f"all:{address}", algorithm="sha256").hexdigest()
    key = "anspruchradar:discovery:v1:" + token
    redis = Redis.from_url(settings.CHECK_RATE_LIMIT_URL)
    try:
        for _ in range(120):
            rate_limit(request, "all", namespace="discovery")
        with pytest.raises(RateLimited):
            rate_limit(request, "all", namespace="discovery")
        assert redis.get(key) == b"121" and 0 < redis.ttl(key) <= 60 and address not in key
    finally:
        redis.delete(key)
        redis.close()


def clone_case(discovery, editor, suffix, *, information=False, closed=False, stale=False):
    _, base, company, category, *_ = discovery
    from apps.cases.editorial import CONTENT_FIELDS

    case = Case.objects.create(slug_de=f"weiter-{suffix}", slug_en=f"additional-{suffix}")
    case.companies.add(company)
    entity = LegalEntity.objects.create(name="Synthetic party " + suffix)
    product = Product.objects.create(
        company=company, legal_entity=entity, name="Synthetic product " + suffix, slug=suffix
    )
    case.products.add(product)
    case.legal_entities.add(entity)
    values = {key: getattr(base, key) for key in CONTENT_FIELDS}
    values.update(
        title_de="Weiterer Vertrag " + suffix,
        title_en="Additional contract " + suffix,
        kind="information" if information else "interactive",
        process_status="ongoing",
    )
    moment = timezone.now() - timedelta(days=9) if stale else timezone.now()
    sources = copy.deepcopy(base.sources)
    sources[0]["read_at"] = moment.isoformat()
    actions = copy.deepcopy(base.actions)
    if closed:
        actions[0]["availability"] = "closed"
        actions[0]["deadlines"] = [
            {
                "source_index": 0,
                "precision": "date",
                "date": str(timezone.now().date() - timedelta(days=1)),
                "timezone": "Europe/Berlin",
                "confirmation": "confirmed",
            }
        ]
    shape = profile(category.pk, company.pk, transfer=not information)
    shape.update(product_ids=[str(product.pk)], legal_entity_ids=[str(entity.pk)])
    draft = CaseDraft.objects.create(
        case=case,
        **values,
        sources=sources,
        actions=actions,
        review_due_at=moment + timedelta(days=5),
        check_definition={} if information else interactive(company.pk),
        discovery_profile=shape,
    )
    with patch("apps.cases.editorial.timezone.now", return_value=moment):
        return case, draft, publish((case, draft), editor)


def test_many_cases_one_brand_keep_contracts_separate_and_paginate(discovery, editor):
    _, _, company, category, *_ = discovery
    for index in range(22):
        clone_case(
            discovery,
            editor,
            f"{index:02d}",
            information=index == 0,
            closed=index == 1,
            stale=index == 2,
        )
    client, initial = start()
    answers = selected(category.pk, company.pk)
    with patch("apps.checks.discovery_api.rate_limit"):
        first = send(client, initial, answers).json()
        second = send(client, initial, answers, cursor=first["next"]).json()
        assert (
            len(first["results"]) == 20 and len(second["results"]) == 3 and second["next"] is None
        )
        rows = first["results"] + second["results"]
        assert len({row["id"] for row in rows}) == 23
        info = next(row for row in rows if row["title"].endswith("00"))
        closed = next(row for row in rows if row["title"].endswith("01"))
        stale = next(row for row in rows if row["title"].endswith("02"))
        assert info["kind"] == "information" and not info["check_available"]
        assert (
            closed["process_status"] == "ongoing"
            and closed["actions"][0]["state"] == "closed"
            and closed["actions"][0]["deadlines"][0]["precision"] == "date"
        )
        assert stale["source_freshness"] == "stale"
        assert info["legal_entities"][0]["name"] != closed["legal_entities"][0]["name"]
        assert all(set(item) == {"id", "name"} for row in rows for item in row["products"])
        assert send(client, initial, answers, limit=51).status_code == 400
        assert (
            send(
                client,
                initial,
                {"services": None, "companies": None, "has_contract": None},
                cursor=first["next"],
            ).status_code
            == 400
        )


def test_profile_preview_token_and_atomic_source_failure(discovery, editor):
    case, draft, *_, revision = discovery
    from apps.cases.editorial import draft_payload, fingerprint, publish_case

    token = fingerprint(draft_payload(case, draft))
    draft.discovery_profile["criteria"][0]["explanation"]["en"] += " Changed."
    draft.save()
    with pytest.raises(ValidationError, match="changed"):
        publish_case(
            case_id=case.pk, actor=editor, expected_fingerprint=token, reason="Old preview"
        )
    before = (
        CaseRevision.objects.count(),
        Publication.objects.count(),
        EditorialLog.objects.count(),
    )
    with (
        patch(
            "apps.cases.editorial.SourceSnapshot.objects.create",
            side_effect=RuntimeError("Synthetic failure"),
        ),
        pytest.raises(RuntimeError),
    ):
        publish((case, draft), editor)
    case.refresh_from_db()
    assert case.current_revision_id == revision.pk
    assert (
        CaseRevision.objects.count(),
        Publication.objects.count(),
        EditorialLog.objects.count(),
    ) == before
