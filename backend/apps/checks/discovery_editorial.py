"""Serialize discovery publication and case-profile validation with one singleton lock."""

import copy
import hashlib
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.cases.models import CaseRevision
from apps.catalogue.models import Category, Company, LegalEntity, Product

from .discovery_definition import scalar_questions, validate_discovery, validate_profile
from .models import DiscoveryDraft, DiscoveryPublication, DiscoveryRevision
from .semantics import signature
from .values import DefinitionError


def lock_draft():
    DiscoveryDraft.objects.get_or_create(pk=1)
    return (
        DiscoveryDraft.objects.select_for_update(of=("self",))
        .select_related("current_revision")
        .get(pk=1)
    )


def current_definition(*, locked=False):
    draft = (
        lock_draft()
        if locked
        else DiscoveryDraft.objects.select_related("current_revision").filter(pk=1).first()
    )
    if (
        not draft
        or not draft.current_revision_id
        or not DiscoveryPublication.objects.filter(revision_id=draft.current_revision_id).exists()
    ):
        return None
    return draft.current_revision.definition


def active_profiles():
    return (
        CaseRevision.objects.filter(
            current_for__withdrawn_at__isnull=True,
            current_for__isnull=False,
            publication__isnull=False,
        )
        .exclude(discovery_profile={})
        .prefetch_related("sources")
    )


def definition_fingerprint(definition):
    dependencies = [
        (str(row.pk), row.discovery_profile) for row in active_profiles().order_by("pk")
    ]
    return hashlib.sha256(
        json.dumps([definition, dependencies], sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def validate_global(definition):
    validate_discovery(definition)
    service_ids = {row["id"] for row in definition["services"]}
    if (
        set(map(str, Category.objects.filter(pk__in=service_ids).values_list("pk", flat=True)))
        != service_ids
    ):
        raise DefinitionError("Service category is missing.")
    questions = scalar_questions(definition)
    for question in questions.values():
        scope = question["semantic"]["scope"]
        for name, model in (
            ("company_ids", Company),
            ("product_ids", Product),
            ("legal_entity_ids", LegalEntity),
        ):
            query = model.objects.filter(pk__in=scope[name])
            if name == "company_ids":
                query = query.filter(editorial_saved_at__isnull=False)
            if set(map(str, query.values_list("pk", flat=True))) != set(scope[name]):
                raise DefinitionError("Shared question references unavailable scope.")
    for revision in active_profiles():
        profile = revision.discovery_profile
        by_id = {str(source.pk): source for source in revision.sources.all()}
        try:
            evidence = [by_id[key] for key in profile["source_ids"]]
            validate_profile(
                profile,
                definition,
                evidence,
                revision.catalogue_snapshot,
                revision.check_definition,
                published=True,
            )
        except (KeyError, TypeError) as error:
            raise DefinitionError("Existing profile evidence is inconsistent.") from error


@transaction.atomic
def publish_discovery(*, actor, expected_fingerprint, reason):
    if not (
        actor.is_active
        and actor.is_staff
        and actor.has_perm("checks.publish_discovery")
        and actor.has_perm("checks.change_discoverydraft")
    ):
        raise PermissionDenied
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 2000:
        raise ValidationError("Record the publication reason.")
    draft = lock_draft()
    token = definition_fingerprint(draft.definition)
    if token != expected_fingerprint:
        raise ValidationError("The definition or linked publications changed. Review again.")
    try:
        validate_global(draft.definition)
    except DefinitionError as error:
        raise ValidationError(str(error)) from error
    if draft.current_revision_id and draft.current_revision.definition == draft.definition:
        return draft.current_revision
    last = DiscoveryRevision.objects.order_by("-number").first()
    revision = DiscoveryRevision.objects.create(
        number=last.number + 1 if last else 1, definition=copy.deepcopy(draft.definition)
    )
    DiscoveryPublication.objects.create(
        revision=revision, actor=actor, reason=reason, fingerprint=token
    )
    draft.current_revision = revision
    draft.save(update_fields=["current_revision", "updated_at"])
    return revision


def compile_profile(profile, definition, source_ids):
    result = copy.deepcopy(profile)
    if result:
        questions = scalar_questions(definition)
        result["question_specs"] = {key: signature(questions[key]) for key in result["questions"]}
        result["source_ids"] = [str(key) for key in source_ids]
    return result
