import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.utils.dateparse import parse_datetime
from test_accounts_saved import account as account

from apps.cases.models import Case, CaseDraft, CaseRevision, Publication
from apps.cases.public_bundle import load_bundle, publish, stage
from apps.checks.engine import evaluate
from apps.checks.models import DiscoveryPublication

pytestmark = pytest.mark.django_db


def test_real_bundle_is_private_until_exact_external_approval_and_preserves_history(
    account, tmp_path
):
    account.is_staff = account.is_superuser = True
    account.save()
    bundle, digest = load_bundle()
    moment = parse_datetime(bundle["reviewed_sources_at"]) + timedelta(minutes=1)
    path = tmp_path / "approval.json"
    with (
        override_settings(RELEASE_SHA="a" * 40, RELEASE_APPROVAL_FILE=str(path)),
        patch("django.utils.timezone.now", return_value=moment),
    ):
        assert stage(account) == stage(account) == digest
        assert CaseDraft.objects.count() == 5 and not Publication.objects.exists()
        assert not Case.objects.exclude(current_revision=None).exists()
        with pytest.raises(ValidationError):
            publish(account)
        value = {
            "approved": True,
            "actor_id": str(account.pk),
            "release_sha": "a" * 40,
            "legal_sha256": "b" * 64,
            "bundle_sha256": digest,
            "case_slugs": [row["slug_de"] for row in bundle["cases"]],
            "index_case_slugs": [],
            "index_company_slugs": [],
        }
        path.write_text(json.dumps({**value, "release_sha": "c" * 40}))
        with pytest.raises(ValidationError):
            publish(account)
        assert not Publication.objects.exists()
        path.write_text(json.dumps(value))
        assert publish(account) == digest
        ids = set(CaseRevision.objects.values_list("pk", flat=True))
        assert publish(account) == digest
        assert set(CaseRevision.objects.values_list("pk", flat=True)) == ids
        assert Publication.objects.count() == 5 and DiscoveryPublication.objects.count() == 1
        assert not CaseRevision.objects.filter(indexing_approved=True).exists()
        assert CaseRevision.objects.filter(kind="interactive").count() == 1


def test_real_arithmetic_is_bounded_to_documented_monthly_payments_and_drafts_are_not_overwritten(
    account,
):
    account.is_staff = account.is_superuser = True
    account.save()
    stage(account)
    bundle, _ = load_bundle()
    definition = bundle["cases"][0]["check_definition"]
    positive = {
        "member": True,
        "paid": True,
        "germany": True,
        "settlement": False,
        "changed": False,
    }
    result = evaluate(
        definition,
        {
            **positive,
            "standard_monthly": True,
            "old_price": "7.99",
            "new_price": "8.99",
            "count": 50,
        },
        "estimate",
    )
    assert result["estimate_minor"] == 5000
    assert (
        evaluate(definition, {**positive, "standard_monthly": False}, "estimate")["estimate_minor"]
        is None
    )
    assert (
        evaluate(definition, {**positive, "changed": True}, "check")["outcome"]
        == "insufficient_data"
    )
    draft = CaseDraft.objects.get(case_id=bundle["cases"][1]["id"])
    draft.summary_de = "Separately edited draft"
    draft.save()
    with pytest.raises(ValidationError):
        stage(account)
    draft.refresh_from_db()
    assert draft.summary_de == "Separately edited draft"
