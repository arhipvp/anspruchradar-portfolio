"""Additional isolated synthetic cases for the checks browser scenarios."""

import copy
import os
from datetime import timedelta
from unittest.mock import patch

from check_examples import definition
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.cases.editorial import draft_payload, fingerprint, publish_case
from apps.cases.models import Case, CaseDraft
from apps.catalogue.models import Company


def seed_checks():
    if (
        settings.SETTINGS_MODULE != "config.settings.test"
        or os.environ.get("CATALOGUE_QA") != "isolated-synthetic-only"
    ):
        raise RuntimeError("Checks seed is limited to isolated synthetic QA")
    if Case.objects.filter(slug_en__startswith="check-").exists():
        raise RuntimeError("Checks QA already contains data")
    brand = Company.objects.get(slug_en="mueller-example")
    editor = get_user_model().objects.get(email="synthetic@example.test")
    base = CaseDraft.objects.get(case__slug_en="test-case-aktuell")
    now = timezone.now()
    for suffix in ("fee", "difference", "stale", "closed", "version", "rate", "no-estimate"):
        moment = now - timedelta(days=9) if suffix == "stale" else now
        case = Case.objects.create(slug_de="pruefung-" + suffix, slug_en="check-" + suffix)
        case.companies.add(brand)
        values = {
            field: getattr(base, field)
            for field in (
                "conditions_de",
                "conditions_en",
                "limitations_de",
                "limitations_en",
                "next_step_de",
                "next_step_en",
            )
        }
        schema = definition(
            "price_difference_v1" if suffix == "difference" else "fee_times_count_v1"
        )
        if suffix == "no-estimate":
            calc_start = next(
                i for i, node in enumerate(schema["nodes"]) if node["id"] == "tariff_changed"
            )
            schema["nodes"] = schema["nodes"][:calc_start]
            schema.pop("estimate")
            schema["tests"] = [test for test in schema["tests"] if test["mode"] == "check"]
        sources = copy.deepcopy(base.sources)
        sources[0].update(url="https://example.test/check-evidence/", read_at=moment.isoformat())
        actions = copy.deepcopy(base.actions)
        actions[0]["availability"] = "closed" if suffix == "closed" else "open"
        actions[0]["deadlines"] = (
            [
                {
                    "precision": "date",
                    "date": str(now.date() - timedelta(days=1)),
                    "timezone": "Europe/Berlin",
                    "source_index": 0,
                    "confirmation": "confirmed",
                }
            ]
            if suffix == "closed"
            else []
        )
        draft = CaseDraft.objects.create(
            case=case,
            **values,
            kind="interactive",
            confirmation="confirmed",
            process_status="ongoing",
            title_de="Synthetische Prüfung " + suffix,
            title_en="Synthetic check " + suffix,
            summary_de="Nur ein synthetischer Testfall, keine reale Rechtsprüfung.",
            summary_en="Synthetic test case only, no real legal assessment.",
            sources=sources,
            actions=actions,
            review_due_at=moment + timedelta(days=5),
            check_definition=schema,
        )
        with patch("apps.cases.editorial.timezone.now", return_value=moment):
            publish_case(
                case_id=case.pk,
                actor=editor,
                expected_fingerprint=fingerprint(draft_payload(case, draft)),
                reason="Isolated synthetic checks QA",
            )
    print("Seven explicitly synthetic checks published only in the disposable QA database")
