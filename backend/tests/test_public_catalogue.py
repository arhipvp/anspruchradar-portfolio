import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from auth_helpers import staff_login
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, OperationalError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from test_editorial import event_values, publish

from apps.cases.editorial import CONTENT_FIELDS, confirm_event, withdraw_case
from apps.cases.models import Case, CaseEvent, CaseRevision
from apps.catalogue.models import Company, CompanyAlias, Product

pytestmark = pytest.mark.django_db


def get(path, **params):
    return Client().get("/api/v1/" + path, params)


def company(editor, name, slug=None):
    slug = slug or str(uuid.uuid4())
    row = Company(name=name, slug_de="de-" + slug, slug_en="en-" + slug)
    row.save_from_editor(editor)
    return row


def test_programmatic_company_is_private_until_editor_save(editor):
    row = Company.objects.create(name="Private", slug_de="privat", slug_en="private")
    assert get("companies/").json() == {"results": [], "next": None}
    assert get(f"companies/{row.pk}/").status_code == 404
    assert get("companies/by-slug/privat/").status_code == 404
    row.save_from_editor(editor)
    response = get(f"companies/{row.pk}/")
    assert response.status_code == 200
    assert response.json()["name"] == "Private"
    assert get("cases/", company_id=str(row.pk)).json()["results"] == []
    assert "no-store" in response["Cache-Control"]


def test_editor_permissions_and_required_company_fields(editor):
    row = Company(name="Valid", slug_de="de", slug_en="en")
    for is_staff in (False, True):
        user = get_user_model().objects.create_user(f"{is_staff}@example.test", is_staff=is_staff)
        with pytest.raises(PermissionDenied):
            row.save_from_editor(user)
    for field in ("name", "slug_de", "slug_en"):
        invalid = Company(name="Valid", slug_de="de", slug_en="en")
        setattr(invalid, field, "")
        with pytest.raises(ValidationError):
            invalid.save_from_editor(editor)
    with pytest.raises(ValidationError):
        Company(name="  ", slug_de="de", slug_en="en").save_from_editor(editor)
    assert not Company.objects.exists()


def test_admin_company_aliases_and_relations_are_atomic(editor):
    row = Company.objects.create(name="Before", slug_de="vorher", slug_en="before")
    client = Client()
    staff_login(client, editor)
    url = reverse("admin:catalogue_company_change", args=[row.pk])
    data = {
        "name": "After",
        "slug_de": "vorher",
        "slug_en": "before",
        "description_de": "Beschreibung",
        "description_en": "Description",
        "aliases-TOTAL_FORMS": "1",
        "aliases-INITIAL_FORMS": "0",
        "aliases-MIN_NUM_FORMS": "0",
        "aliases-MAX_NUM_FORMS": "1000",
        "aliases-0-name": "Alias",
        "_save": "Save",
    }
    with patch(
        "apps.catalogue.admin.CompanyAdmin.save_related", side_effect=IntegrityError("test")
    ):
        with pytest.raises(IntegrityError):
            client.post(url, data)
    row.refresh_from_db()
    assert row.name == "Before" and row.editorial_saved_at is None
    assert client.post(url, {**data, "slug_en": ""}).status_code == 200
    row.refresh_from_db()
    assert row.editorial_saved_at is None
    assert client.post(url, data).status_code == 302
    assert get(f"companies/{row.pk}/").json()["aliases"] == ["Alias"]


def test_public_slugs_permanent_but_names_change(editorial_case, editor):
    case, _ = editorial_case
    row = case.companies.get()
    old = row.slug_en
    row.slug_en = "changed"
    with pytest.raises(ValidationError):
        row.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        Company.objects.filter(pk=row.pk).update(slug_en="changed")
    with pytest.raises(IntegrityError), transaction.atomic():
        Company.objects.filter(pk=row.pk).update(editorial_saved_at=None)
    row.refresh_from_db()
    row.name = "Renamed"
    row.save_from_editor(editor)
    assert get(f"companies/by-slug/{old}/", locale="en").json()["name"] == "Renamed"
    revision = publish(editorial_case, editor)
    withdraw_case(case_id=case.pk, actor=editor, revision_id=revision.pk, reason="Test")
    case.refresh_from_db()
    case.slug_en = "changed"
    with pytest.raises(ValidationError):
        case.save()
    with pytest.raises(IntegrityError), transaction.atomic():
        Case.objects.filter(pk=case.pk).update(slug_en="changed")


def test_company_readiness_required_before_publication(editorial_case, editor):
    case, _ = editorial_case
    private = Company.objects.create(name="Private", slug_de="privat", slug_en="private")
    case.companies.add(private)
    with pytest.raises(ValidationError, match="editorial interface"):
        publish(editorial_case, editor)
    assert get("cases/").json()["results"] == []


def test_search_unicode_alias_product_ranking_and_company_separation(editor):
    exact = company(editor, "Müller")
    CompanyAlias.objects.create(company=exact, name="Mueller")
    CompanyAlias.objects.create(company=exact, name="MÜLLER")
    alias = company(editor, "Other brand")
    CompanyAlias.objects.create(company=alias, name="Müller")
    product = company(editor, "Contract company")
    Product.objects.create(company=product, name="Müller", slug="contract")
    prefix = company(editor, "Müller Group")
    substring = company(editor, "Example Müller")
    Company.objects.create(name="Müller secret", slug_de="secret", slug_en="secret")
    response = get("companies/", q="  ＭÜＬＬＥＲ  ")
    assert [row["id"] for row in response.json()["results"]] == [
        str(row.pk) for row in (exact, alias, product, prefix, substring)
    ]
    assert get("companies/", q="mueller").json()["results"][0]["id"] == str(exact.pk)
    assert get("companies/", q="muller").json()["results"] == []
    assert get("companies/", q="No such company").json()["results"] == []


def test_cursor_pagination_deduplicates_and_binds_query_locale_limit(editor):
    rows = [company(editor, f"Match {index:02}") for index in range(23)]
    for row in rows:
        CompanyAlias.objects.create(company=row, name="Match alias one")
        CompanyAlias.objects.create(company=row, name="Match alias two")
    first = get("companies/", q="match").json()
    assert len(first["results"]) == 20 and first["next"]
    second = get("companies/", q="match", cursor=first["next"]).json()
    assert len(second["results"]) == 3 and second["next"] is None
    assert len({row["id"] for row in first["results"] + second["results"]}) == 23
    for changed in ({"locale": "en"}, {"limit": "1"}):
        assert get("companies/", q="match", cursor=first["next"], **changed).status_code == 400
    assert get("companies/", q="other", cursor=first["next"]).status_code == 400
    assert len(get("companies/", limit=50).json()["results"]) == 23


@pytest.mark.parametrize(
    "params",
    [
        {"locale": "fr"},
        {"locale": ""},
        {"limit": 0},
        {"limit": 51},
        {"limit": "x"},
        {"cursor": "tampered"},
        {"cursor": "x" * 4097},
        {"q": "x" * 201},
        {"unknown": "secret"},
    ],
)
def test_invalid_company_parameters_are_safe_400(params):
    response = get("companies/", **params)
    assert response.status_code == 400
    assert set(response.json()) == {"code", "message", "request_id"}
    assert response.json()["request_id"]
    assert "secret" not in response.json()["message"]


def test_repeated_params_invalid_company_filter_and_wrong_locale_slug(editor):
    row = company(editor, "Example")
    assert Client().get("/api/v1/companies/?locale=de&locale=en").status_code == 400
    assert get("cases/", company_id="").status_code == 400
    assert get("cases/", company_id="bad").status_code == 400
    assert get("cases/", company_id=str(uuid.uuid4())).status_code == 404
    assert get(f"companies/by-slug/{row.slug_en}/").status_code == 404
    assert get(f"companies/by-slug/{row.slug_en}/", locale="en").status_code == 200
    assert Client().post("/api/v1/companies/", {}).status_code == 405


def test_case_snapshot_visibility_and_no_private_fields(editorial_case, editor):
    case, draft = editorial_case
    assert get(f"cases/{case.pk}/").status_code == 404
    revision = publish(editorial_case, editor)
    old_company = case.companies.get()
    other = company(editor, "Other contract")
    case.companies.set([other])
    old_company.name = "Live renamed company"
    old_company.save_from_editor(editor)
    draft.title_en = "Secret draft title"
    draft.save()
    result = get(f"cases/{case.pk}/", locale="en").json()
    assert result["title"] == revision.title_en
    assert result["companies"][0]["name"] == "Test"
    assert result["sources"][0]["publisher"] == "Synthetic source"
    encoded = json.dumps(result)
    for private in (
        "evidence_note",
        "reviewed_by",
        "actor",
        "reason",
        "draft",
        "fingerprint",
        "confirmation_key",
        "Human checked",
        "editor@example",
    ):
        assert private not in encoded
    assert get("cases/", company_id=str(old_company.pk)).json()["results"][0]["id"] == str(case.pk)
    assert get("cases/", company_id=str(other.pk)).json()["results"] == []
    assert get(f"cases/by-slug/{case.slug_en}/", locale="en").status_code == 200
    assert not result["check_available"]
    withdraw_case(case_id=case.pk, actor=editor, revision_id=revision.pk, reason="Hidden")
    assert get("cases/").json()["results"] == []
    assert get(f"cases/{case.pk}/").status_code == 404
    assert get(f"cases/by-slug/{case.slug_en}/", locale="en").status_code == 404


def test_unsealed_current_revision_and_events_are_hidden(editorial_case, editor):
    case, draft = editorial_case
    revision = CaseRevision.objects.create(
        case=case, number=1, **{field: getattr(draft, field) for field in CONTENT_FIELDS}
    )
    Case.objects.filter(pk=case.pk).update(current_revision=revision)
    assert get(f"cases/{case.pk}/").status_code == 404


def test_confirmed_history_survives_revision_and_is_paginated(editorial_case, editor):
    case, draft = editorial_case
    first = publish(editorial_case, editor)
    first_event = confirm_event(case_id=case.pk, actor=editor, **event_values(first))
    # Programmatic event on a sealed revision still has no confirmation audit seal.
    raw = {
        key: value
        for key, value in event_values(first).items()
        if key not in {"revision_id", "reason"}
    }
    CaseEvent.objects.create(
        revision=first, confirmed_by=editor, confirmed_at=timezone.now(), **raw
    )
    draft.title_en = "Revision two"
    draft.save()
    second = publish(editorial_case, editor)
    second_event = confirm_event(case_id=case.pk, actor=editor, **event_values(second))
    result = get(f"cases/{case.pk}/", locale="en", limit=1).json()
    assert result["events"]["results"][0]["id"] == str(second_event.pk)
    assert result["events"]["results"][0]["revision_number"] == 2
    assert result["events"]["next"]
    next_result = get(
        f"cases/{case.pk}/", locale="en", limit=1, cursor=result["events"]["next"]
    ).json()
    assert next_result["events"]["results"][0]["id"] == str(first_event.pk)
    assert next_result["events"]["next"] is None
    assert "events" not in get("cases/").json()["results"][0]


def test_case_list_cursor(editorial_case, editor):
    case, draft = editorial_case
    publish(editorial_case, editor)
    other = Case.objects.create(slug_de="zweites", slug_en="second")
    other.companies.set(case.companies.all())
    draft.pk = None
    draft.case = other
    draft.save()
    publish((other, draft), editor)
    first = get("cases/", limit=1).json()
    second = get("cases/", limit=1, cursor=first["next"]).json()
    assert first["results"][0]["id"] == str(other.pk)
    assert second["results"][0]["id"] == str(case.pk) and second["next"] is None


def test_date_only_deadline_timezones_and_stale_review_do_not_close_process(editorial_case, editor):
    case, draft = editorial_case
    now = datetime(2026, 10, 27, 22, 30, tzinfo=UTC)
    draft.sources[0]["read_at"] = now.isoformat()
    draft.actions[0]["deadlines"] = [
        {
            "source_index": 0,
            "precision": "date",
            "date": "2026-10-29",
            "timezone": "Europe/Berlin",
            "confirmation": "confirmed",
        }
    ]
    draft.process_status = "ongoing"
    draft.review_due_at = now + timedelta(hours=23)
    draft.save()
    with patch("apps.cases.editorial.timezone.now", return_value=now):
        publish(editorial_case, editor)
    with patch("apps.catalogue.public_api.timezone.now", return_value=now + timedelta(hours=25)):
        result = get(f"cases/{case.pk}/").json()
        assert result["source_freshness"] == "stale"
        assert result["actions"][0]["state"] == "stale"
        deadline = result["actions"][0]["deadlines"][0]
        assert deadline["state"] == "today" and deadline["instant"] is None
        assert result["actions"][0]["official_url"] is None
    with patch("apps.catalogue.public_api.timezone.now", return_value=now + timedelta(days=3)):
        result = get(f"cases/{case.pk}/").json()
        assert result["process_status"] == "ongoing"
        assert result["actions"][0]["deadlines"][0]["state"] == "expired"
        assert result["sources"]


def test_exact_deadline_expires_while_sources_are_fresh(editorial_case, editor):
    case, draft = editorial_case
    now = datetime(2026, 10, 27, 20, 30, tzinfo=UTC)
    draft.sources[0]["read_at"] = now.isoformat()
    draft.actions[0]["deadlines"] = [
        {
            "source_index": 0,
            "precision": "instant",
            "instant": (now + timedelta(hours=2)).isoformat(),
            "timezone": "America/Los_Angeles",
            "confirmation": "confirmed",
        }
    ]
    draft.review_due_at = now + timedelta(hours=12)
    draft.process_status = "ongoing"
    draft.save()
    with patch("apps.cases.editorial.timezone.now", return_value=now):
        publish(editorial_case, editor)
    with patch("apps.catalogue.public_api.timezone.now", return_value=now + timedelta(hours=1)):
        result = get(f"cases/{case.pk}/").json()
        assert result["actions"][0]["official_url"]
        assert result["actions"][0]["deadlines"][0]["date"] is None
    with patch("apps.catalogue.public_api.timezone.now", return_value=now + timedelta(hours=2)):
        result = get(f"cases/{case.pk}/").json()
        assert result["source_freshness"] == "fresh"
        assert result["actions"][0]["state"] == "expired"
        assert result["actions"][0]["official_url"] is None
        assert result["process_status"] == "ongoing"


@pytest.mark.parametrize("path", ["companies/", "cases/"])
def test_database_failure_is_503_not_empty_or_leaked(path):
    target = "companies" if path == "companies/" else "cases"
    with patch(f"apps.catalogue.public_api.{target}", side_effect=OperationalError("private db")):
        response = get(path, locale="en")
    assert response.status_code == 503
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"
    assert "private db" not in response.content.decode()
