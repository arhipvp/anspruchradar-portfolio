"""Opt-in, disposable synthetic discovery data; never seed the normal catalogue."""

import copy
import os
from datetime import timedelta
from unittest.mock import patch

from discovery_examples import definition as discovery_definition
from discovery_examples import interactive as discovery_case_definition
from discovery_examples import profile as discovery_profile
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.cases.editorial import draft_payload, fingerprint, publish_case
from apps.cases.models import Case, CaseDraft
from apps.catalogue.models import Category, Company, CompanyAlias, LegalEntity, Product
from apps.checks.discovery_editorial import definition_fingerprint, publish_discovery
from apps.checks.models import DiscoveryDraft


def seed_discovery():
    if (
        settings.SETTINGS_MODULE != "config.settings.test"
        or os.environ.get("CATALOGUE_QA") != "isolated-synthetic-only"
        or os.environ.get("DISCOVERY_QA_PROJECT")
        not in {"anspruchradar-discovery-qa", "anspruchradar-accounts-qa"}
    ):
        raise RuntimeError("Discovery seed is limited to its isolated synthetic project")
    if DiscoveryDraft.objects.exists() or Company.objects.filter(slug_en="finder-brand").exists():
        raise RuntimeError("Discovery fixtures already exist")
    editor = get_user_model().objects.get(email="synthetic@example.test")
    category = Category.objects.create(
        name="Discovery synthetic",
        slug="discovery-synthetic",
        name_de="Synthetische Bankdienste",
        name_en="Synthetic banking services",
    )
    brand = Company(
        name="Discovery Prüfmarke — Synthetic", slug_de="finder-marke", slug_en="finder-brand"
    )
    brand.save_from_editor(editor)
    brand.categories.add(category)
    CompanyAlias.objects.create(company=brand, name="Pruefmarke")
    CompanyAlias.objects.create(company=brand, name="Prüfmarke")
    empty = Company(
        name="Discovery Empty — Synthetic", slug_de="finder-leer", slug_en="finder-empty"
    )
    empty.save_from_editor(editor)
    empty.categories.add(category)
    for index in range(23):
        option = Company(
            name=f"Discovery Option {index:02d} — Synthetic",
            slug_de=f"finder-option-{index}",
            slug_en=f"finder-option-{index}",
        )
        option.save_from_editor(editor)
        option.categories.add(category)
    bank = DiscoveryDraft.objects.create(
        definition=discovery_definition(category.pk, brand.pk, empty.pk, extras=6)
    )
    publish_discovery(
        actor=editor,
        expected_fingerprint=definition_fingerprint(bank.definition),
        reason="Synthetic discovery QA reviewed only",
    )
    base = CaseDraft.objects.get(case__slug_en="test-case-aktuell")
    now = timezone.now()
    for suffix in ("fee", "information", "stale", "closed", "version"):
        case = Case.objects.create(slug_de="finder-" + suffix, slug_en="finder-" + suffix)
        case.companies.add(brand)
        party = LegalEntity.objects.create(
            name="Synthetic Contract " + ("B" if suffix == "information" else "A")
        )
        product = Product.objects.create(
            company=brand,
            legal_entity=party,
            category=category,
            name="Synthetic Product " + ("Beta" if suffix == "information" else "Alpha"),
            slug=suffix,
        )
        case.products.add(product)
        case.legal_entities.add(party)
        moment = now - timedelta(days=9) if suffix == "stale" else now
        sources = copy.deepcopy(base.sources)
        sources[0].update(
            url="https://example.test/discovery-evidence/", read_at=moment.isoformat()
        )
        actions = copy.deepcopy(base.actions)
        if suffix == "closed":
            actions[0]["availability"] = "closed"
            actions[0]["deadlines"] = [
                {
                    "source_index": 0,
                    "precision": "date",
                    "date": str(now.date() - timedelta(days=1)),
                    "timezone": "Europe/Berlin",
                    "confirmation": "confirmed",
                }
            ]
        schema = {} if suffix == "information" else discovery_case_definition(brand.pk)
        profile = discovery_profile(category.pk, brand.pk, transfer=suffix != "information")
        profile.update(product_ids=[str(product.pk)], legal_entity_ids=[str(party.pk)])
        draft = CaseDraft.objects.create(
            case=case,
            title_de="Synthetischer Finderfall " + suffix,
            title_en="Synthetic finder case " + suffix,
            summary_de="Nur synthetische Vorauswahl, keine reale rechtliche Einschätzung.",
            summary_en="Synthetic preselection only, no real legal assessment.",
            **{
                field: getattr(base, field)
                for field in (
                    "conditions_de",
                    "conditions_en",
                    "limitations_de",
                    "limitations_en",
                    "next_step_de",
                    "next_step_en",
                )
            },
            kind="information" if suffix == "information" else "interactive",
            process_status="ongoing",
            confirmation="confirmed",
            sources=sources,
            actions=actions,
            review_due_at=moment + timedelta(hours=12),
            check_definition=schema,
            discovery_profile=profile,
        )
        with patch("apps.cases.editorial.timezone.now", return_value=moment):
            publish_case(
                case_id=case.pk,
                actor=editor,
                expected_fingerprint=fingerprint(draft_payload(case, draft)),
                reason="Isolated synthetic discovery QA",
            )
    print(
        "Five synthetic discovery cases and paginated company options ready in disposable QA only"
    )
