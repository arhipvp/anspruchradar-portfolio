from datetime import date, timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.cases.models import (
    ActionDeadline,
    Case,
    CaseAction,
    CaseDraft,
    CaseRevision,
    SourceReference,
    SourceSnapshot,
)
from apps.catalogue.models import Company, CompanyAlias, LegalEntity, Product

pytestmark = pytest.mark.django_db


@pytest.fixture
def case():
    return Case.objects.create(slug_de="synthetischer-fall", slug_en="synthetic-case")


def revision(case, number=1, **extra):
    return CaseRevision.objects.create(
        case=case,
        number=number,
        title_de="Synthetisch",
        title_en="Synthetic",
        summary_de="Nur Testdaten",
        summary_en="Test data only",
        **extra,
    )


def test_aliases_do_not_merge_brands_and_contracts(case):
    a = Company.objects.create(name="Synthetic A", slug_de="test-a", slug_en="test-a")
    b = Company.objects.create(name="Synthetic B", slug_de="test-b", slug_en="test-b")
    alias = CompanyAlias.objects.create(company=a, name="  Straße   Test ")
    CompanyAlias.objects.create(company=b, name="Straße Test")
    assert alias.normalized_name == "strasse test"
    with pytest.raises(IntegrityError), transaction.atomic():
        CompanyAlias.objects.create(company=a, name="STRASSE TEST")
    legal = LegalEntity.objects.create(name="Synthetic contract party")
    mobile = Product.objects.create(name="Mobile", company=a, legal_entity=legal, slug="mobile")
    fixed = Product.objects.create(name="Fixed", company=a, slug="fixed")
    case.companies.add(a)
    case.products.add(mobile)
    other = Case.objects.create(slug_de="anderer-test", slug_en="other-test")
    other.companies.add(a)
    other.products.add(fixed)
    assert a.cases.count() == 2
    assert list(case.products.all()) == [mobile]


def test_unknown_contract_party_country_is_not_assumed_german():
    legal = LegalEntity.objects.create(name="Synthetic unknown country")
    assert legal.country_code == ""


def test_drafts_do_not_publish_and_history_is_immutable(case):
    draft = CaseDraft.objects.create(
        case=case, title_de="Draft", title_en="Draft", summary_de="Test", summary_en="Test"
    )
    draft.summary_en = "Changed draft"
    draft.save()
    old = revision(case)
    assert case.current_revision_id is None
    new = revision(case, 2)
    case.current_revision = new
    case.save()
    old.title_en = "Silent change"
    with pytest.raises(ValidationError):
        old.save()
    with pytest.raises(ValidationError):
        CaseRevision.objects.filter(pk=old.pk).update(title_en="Silent change")
    with pytest.raises(ValidationError):
        CaseRevision.objects.filter(pk=old.pk).delete()
    assert CaseRevision.objects.get(pk=old.pk).title_en == "Synthetic"


def test_current_revision_cannot_point_at_another_case(case):
    other = Case.objects.create(slug_de="test-2", slug_en="test-2")
    case.current_revision = revision(other)
    with pytest.raises(ValidationError):
        case.save()


def test_database_rejects_silent_rewrites_and_deletes(case):
    old = revision(case)
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE cases_caserevision SET summary_en = %s WHERE id = %s",
            ["Silent rewrite", old.pk],
        )
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM cases_caserevision WHERE id = %s", [old.pk])
    assert CaseRevision.objects.get(pk=old.pk).summary_en == "Test data only"


def test_revision_constraints_exist_in_postgresql(case):
    revision(case)
    with pytest.raises(IntegrityError), transaction.atomic():
        CaseRevision.objects.bulk_create([CaseRevision(case=case, number=1)])
    with pytest.raises(IntegrityError), transaction.atomic():
        CaseRevision.objects.bulk_create([CaseRevision(case=case, number=0)])
    with pytest.raises(ValidationError):
        revision(case, 2, review_due_at=timezone.now())


def test_source_snapshot_preserves_old_url(case):
    old = revision(case)
    source = SourceReference.objects.create(
        case=case, url="https://example.test/first/", publisher="Synthetic source"
    )
    snapshot = SourceSnapshot.objects.create(revision=old, source=source, url=source.url)
    source.url = "https://example.test/corrected/"
    source.save()
    snapshot.refresh_from_db()
    assert snapshot.url == "https://example.test/first/"
    with pytest.raises(ValidationError):
        snapshot.delete()


def test_closed_action_and_expired_day_do_not_close_proceedings(case):
    current = revision(case, process_status="ongoing")
    action = CaseAction.objects.create(
        revision=current, label_de="Test", label_en="Test", availability="closed"
    )
    source = SourceReference.objects.create(
        case=case, url="https://example.test/", publisher="Synthetic source"
    )
    snapshot = SourceSnapshot.objects.create(revision=current, source=source, url=source.url)
    deadline = ActionDeadline.objects.create(
        action=action, source=snapshot, precision="date", date=date(2024, 2, 29)
    )
    assert deadline.instant is None
    current.refresh_from_db()
    assert current.process_status == "ongoing"
    assert current.confirmation == "unverified"


def test_deadline_precision_and_source_link_are_checked(case):
    current = revision(case)
    action = CaseAction.objects.create(revision=current, label_de="Test", label_en="Test")
    source = SourceReference.objects.create(
        case=case, url="https://example.test/", publisher="Test"
    )
    snapshot = SourceSnapshot.objects.create(revision=current, source=source, url=source.url)
    with pytest.raises(ValidationError):
        ActionDeadline.objects.create(
            action=action,
            source=snapshot,
            precision="date",
            date=date.today(),
            instant=timezone.now(),
        )
    with pytest.raises(IntegrityError), transaction.atomic():
        ActionDeadline.objects.bulk_create(
            [ActionDeadline(action=action, source=snapshot, precision="date")]
        )
    with pytest.raises(ValidationError):
        ActionDeadline.objects.create(
            action=action,
            source=snapshot,
            precision="instant",
            instant=timezone.now() + timedelta(days=1),
            timezone="Mars/Test",
        )
