"""Synthetic browser data, callable only in an empty, explicitly isolated QA stack."""

import copy
import os
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.cases.editorial import (
    confirm_event,
    draft_payload,
    fingerprint,
    publish_case,
    withdraw_case,
)
from apps.cases.models import Case, CaseDraft, CaseEvent
from apps.catalogue.models import Company, CompanyAlias, LegalEntity, Product


def seed():
    if (
        settings.SETTINGS_MODULE != "config.settings.test"
        or os.environ.get("CATALOGUE_QA") != "isolated-synthetic-only"
        or Company.objects.exists()
        or get_user_model().objects.exists()
    ):
        raise RuntimeError("Seed requires the empty, isolated synthetic QA stack")
    editor = get_user_model().objects.create_superuser("synthetic@example.test", None)
    brand = Company(
        name="Müller Beispiel — Synthetic",
        slug_de="mueller-beispiel",
        slug_en="mueller-example",
        description_de="Synthetisches Testunternehmen. Keine realen Ansprüche.",
        description_en="Synthetic test company. No real claims.",
    )
    brand.save_from_editor(editor)
    CompanyAlias.objects.create(company=brand, name="Mueller Beispiel")
    entity = LegalEntity.objects.create(name="Synthetic Contract GmbH")
    brand.legal_entities.add(entity)
    product = Product.objects.create(
        company=brand, name="Synthetic Tarif Alpha", legal_entity=entity, slug="alpha"
    )
    empty = Company(name="Synthetic Empty Company", slug_de="ohne-faelle", slug_en="no-cases")
    empty.save_from_editor(editor)
    long_name = Company(
        name="Synthetic Long " + "L" * 180, slug_de="langer-name", slug_en="long-name"
    )
    long_name.save_from_editor(editor)
    Company.objects.create(name="Synthetic Hidden Company", slug_de="hidden", slug_en="hidden")
    now = timezone.now()

    def make_case(suffix, moment, date=None, availability="open"):
        case = Case.objects.create(slug_de="testfall-" + suffix, slug_en="test-case-" + suffix)
        case.companies.add(brand)
        case.products.add(product)
        case.legal_entities.add(entity)
        actions = [
            {
                "label_de": "Synthetische offizielle Informationen",
                "label_en": "Synthetic official information",
                "official_url": "https://example.test/official/",
                "availability": availability,
                "deadlines": [
                    {
                        "source_index": 0,
                        "precision": "date",
                        "date": date.isoformat(),
                        "confirmation": "confirmed",
                        "timezone": "Europe/Berlin",
                    }
                ]
                if date
                else [],
            }
        ]
        draft = CaseDraft.objects.create(
            case=case,
            title_de="Synthetischer Testfall " + suffix,
            title_en="Synthetic test case "
            + suffix
            + (" W" + "W" * 170 if suffix == "veraltet" else ""),
            summary_de="Nur Testdaten: Bedingungen und Quellen vor einem nächsten Schritt prüfen.",
            summary_en="Test data only: review the conditions and sources before any next step.",
            conditions_de="Nur Tarif Alpha. Andere Verträge sind nicht erfasst.",
            conditions_en="Tariff Alpha only. Other contracts are outside this scope.",
            limitations_de="Kein bestätigtes Recht auf Rückzahlung; synthetischer Test.",
            limitations_en="No confirmed right to a refund; synthetic test.",
            next_step_de=(
                "Die verlinkte Quelle lesen und die veröffentlichten Bedingungen vergleichen."
            ),
            next_step_en="Read the linked source and compare the published conditions.",
            confirmation="confirmed",
            process_status="ongoing",
            review_due_at=moment + timedelta(hours=12),
            sources=[
                {
                    "url": "https://example.test/evidence/",
                    "publisher": "Synthetic Source",
                    "access": "read",
                    "read_at": moment.isoformat(),
                    "page_date": moment.date().isoformat(),
                    "evidence_note": "PRIVATE EVIDENCE MUST NEVER APPEAR",
                }
            ],
            actions=actions,
        )
        with patch("apps.cases.editorial.timezone.now", return_value=moment):
            revision = publish_case(
                case_id=case.pk,
                actor=editor,
                expected_fingerprint=fingerprint(draft_payload(case, draft)),
                reason="Synthetic browser QA only",
            )
        return case, draft, revision

    current, draft, revision = make_case("aktuell", now, now.date() + timedelta(days=3))
    confirm_event(
        case_id=current.pk,
        actor=editor,
        revision_id=revision.pk,
        confirmation_key=uuid.uuid4(),
        reason="Synthetic separate event",
        title_de="Synthetisches bestätigtes Ereignis",
        title_en="Synthetic confirmed event",
        summary_de="Nur Testdaten.",
        summary_en="Test data only.",
        event_date=now.date(),
    )
    CaseEvent.objects.create(
        revision=revision,
        title_de="PRIVATE EVENT",
        title_en="PRIVATE EVENT",
        summary_de="PRIVATE EVENT",
        summary_en="PRIVATE EVENT",
        event_date=now.date(),
        confirmed_by=editor,
        confirmed_at=now,
    )
    draft.title_de = "PRIVATE DRAFT"
    draft.title_en = "PRIVATE DRAFT"
    draft.sources = copy.deepcopy(draft.sources)
    draft.sources[0]["url"] = "https://example.test/private-draft/"
    draft.save()
    make_case("veraltet", now - timedelta(days=3), now.date() - timedelta(days=1))
    make_case("heute", now, timezone.localdate(timezone=timezone.get_default_timezone()))
    withdrawn, _, rev = make_case("withdrawn", now)
    withdraw_case(case_id=withdrawn.pk, actor=editor, revision_id=rev.pk, reason="Synthetic hidden")
    print(
        "Synthetic catalogue ready: 3 public companies, 3 public cases; private controls included"
    )
