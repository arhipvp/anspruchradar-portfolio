"""Stage reviewed product content; opening it requires an external owner approval."""

import hashlib
import json
import re
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.dateparse import parse_datetime

from apps.catalogue.models import Category, Company
from apps.checks.discovery_editorial import definition_fingerprint, publish_discovery
from apps.checks.models import DiscoveryDraft

from .editorial import draft_payload, fingerprint, publish_case, require_editor
from .models import Case, CaseDraft, Publication

BUNDLE = Path(__file__).parent / "content" / "public-v1.json"


def load_bundle():
    raw = BUNDLE.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def approval(bundle, digest):
    try:
        value = json.loads(Path(settings.RELEASE_APPROVAL_FILE).read_text())
        slugs = {row["slug_de"] for row in bundle["cases"]}
        companies = {row["slug_de"] for row in bundle["companies"]}
        if (
            value["bundle_sha256"] != digest
            or not re.fullmatch(r"[a-f0-9]{40}", settings.RELEASE_SHA)
            or value["release_sha"] != settings.RELEASE_SHA
            or not re.fullmatch(r"[a-f0-9]{64}", value["legal_sha256"])
            or set(value["case_slugs"]) != slugs
            or not set(value["index_case_slugs"]) <= slugs
            or not set(value["index_company_slugs"]) <= companies
            or value["approved"] is not True
        ):
            raise ValueError
        return value
    except (OSError, ValueError, KeyError, TypeError):
        raise ValidationError(
            "The exact release and content need recorded owner approval."
        ) from None


@transaction.atomic
def stage(actor):
    require_editor(actor)
    bundle, digest = load_bundle()
    reason = "Owner-approved public content bundle " + digest
    for row in bundle["categories"]:
        values = {key: row[key] for key in ("slug", "name_de", "name_en")}
        value, created = Category.objects.get_or_create(
            pk=row["id"], defaults={**values, "name": row["name_de"]}
        )
        if not created and any(getattr(value, key) != raw for key, raw in values.items()):
            raise ValidationError("Existing category differs; review it separately.")
    for row in bundle["companies"]:
        values = {
            key: row[key]
            for key in ("name", "slug_de", "slug_en", "description_de", "description_en")
        }
        value = Company.objects.filter(pk=row["id"]).first()
        if value:
            if any(getattr(value, key) != raw for key, raw in values.items()):
                raise ValidationError("Existing company differs; review it separately.")
        else:
            value = Company(id=row["id"], **values)
            value.save_from_editor(actor)
            value.categories.add(row["category_id"])
    discovery, _ = DiscoveryDraft.objects.get_or_create(
        pk=1, defaults={"definition": bundle["discovery"]}
    )
    if discovery.definition != bundle["discovery"]:
        raise ValidationError("Existing discovery differs; do not replace editorial history.")
    due = parse_datetime(bundle["reviewed_sources_at"]) + timedelta(days=7)
    for row in bundle["cases"]:
        case, created = Case.objects.get_or_create(
            pk=row["id"], defaults={key: row[key] for key in ("slug_de", "slug_en")}
        )
        if created:
            case.companies.add(row["company_id"])
        elif (
            case.slug_de != row["slug_de"]
            or case.slug_en != row["slug_en"]
            or set(map(str, case.companies.values_list("pk", flat=True))) != {row["company_id"]}
        ):
            raise ValidationError("Existing case scope differs; review it separately.")
        if case.current_revision_id:
            if not Publication.objects.filter(
                revision=case.current_revision, reason=reason
            ).exists():
                raise ValidationError("Existing published history cannot be replaced by an import.")
            continue
        draft, created = CaseDraft.objects.get_or_create(
            case=case,
            defaults={
                **row["content"],
                "sources": row["sources"],
                "actions": row["actions"],
                "check_definition": row["check_definition"],
                "discovery_profile": row["discovery_profile"],
                "review_due_at": due,
            },
        )
        if not created:
            actions = [
                {key: value for key, value in action.items() if key != "identity"}
                for action in draft.actions
            ]
            for action in actions:
                action["deadlines"] = [
                    {key: value for key, value in deadline.items() if key != "identity"}
                    for deadline in action["deadlines"]
                ]
            if (
                any(getattr(draft, key) != value for key, value in row["content"].items())
                or draft.sources != row["sources"]
                or actions != row["actions"]
                or draft.check_definition != row["check_definition"]
                or draft.discovery_profile != row["discovery_profile"]
                or draft.review_due_at != due
            ):
                raise ValidationError("Existing draft differs; do not overwrite a review.")
    return digest


@transaction.atomic
def publish(actor):
    require_editor(actor)
    bundle, digest = load_bundle()
    allowed = approval(bundle, digest)
    if str(actor.pk) != allowed.get("actor_id"):
        raise ValidationError("Approval belongs to another editorial actor.")
    stage(actor)
    reason = "Owner-approved public content bundle " + digest
    discovery = DiscoveryDraft.objects.get(pk=1)
    if not discovery.current_revision_id:
        publish_discovery(
            actor=actor,
            expected_fingerprint=definition_fingerprint(discovery.definition),
            reason=reason,
        )
    for row in bundle["cases"]:
        case = Case.objects.get(pk=row["id"])
        if case.current_revision_id:
            if case.current_revision.indexing_approved != (
                row["slug_de"] in allowed["index_case_slugs"]
            ):
                raise ValidationError("Indexing changes need a new editorial publication.")
            continue
        draft = CaseDraft.objects.get(case=case)
        draft.indexing_approved = row["slug_de"] in allowed["index_case_slugs"]
        draft.save(update_fields=["indexing_approved"])
        publish_case(
            case_id=case.pk,
            actor=actor,
            expected_fingerprint=fingerprint(draft_payload(case, draft)),
            reason=reason,
        )
    for row in bundle["companies"]:
        company = Company.objects.get(pk=row["id"])
        enabled = row["slug_de"] in allowed["index_company_slugs"]
        if company.indexing_approved != enabled:
            company.indexing_approved = enabled
            company.save_from_editor(actor)
    return digest
