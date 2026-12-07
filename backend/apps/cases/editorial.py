"""Human-confirmed publication and transactional notification boundary."""

import hashlib
import json
import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from apps.checks.definitions import validate_definition
from apps.checks.values import DefinitionError

from .editorial_validation import DraftStructure
from .models import (
    ActionDeadline,
    BilingualContent,
    Case,
    CaseAction,
    CaseDraft,
    CaseEvent,
    CaseKind,
    CaseRevision,
    Confirmation,
    EditorialLog,
    Publication,
    SourceReference,
    SourceSnapshot,
)

CONTENT_FIELDS = tuple(field.name for field in BilingualContent._meta.fields)


def require_editor(actor):
    if not (actor.is_active and actor.is_staff and actor.has_perm("cases.publish_case")):
        raise PermissionDenied


def catalogue_snapshot(case):
    return {
        "companies": list(case.companies.order_by("id").values("id", "name", "slug_de", "slug_en")),
        "legal_entities": list(case.legal_entities.order_by("id").values("id", "name")),
        "products": list(
            case.products.order_by("id").values("id", "name", "company_id", "legal_entity_id")
        ),
    }


def draft_payload(case, draft):
    return {
        "content": {name: getattr(draft, name) for name in CONTENT_FIELDS},
        "sources": draft.sources,
        "actions": draft.actions,
        "check_definition": draft.check_definition,
        "discovery_profile": draft.discovery_profile,
        "review_due_at": draft.review_due_at,
        "catalogue": catalogue_snapshot(case),
        "slugs": [case.slug_de, case.slug_en],
    }


def fingerprint(payload):
    encoded = json.dumps(payload, cls=DjangoJSONEncoder, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def deadline_expired(deadline, now):
    if deadline["precision"] == "instant":
        return deadline["instant"] <= now
    return deadline["date"] < now.astimezone(ZoneInfo(deadline["timezone"])).date()


def validate_publication(case, draft, now):
    errors = []
    case.full_clean()
    for name in CONTENT_FIELDS:
        if name.endswith(("_de", "_en")) and not getattr(draft, name).strip():
            errors.append(f"Complete {name}.")
    if draft.kind != CaseKind.INTERACTIVE and draft.check_definition:
        errors.append("Information-only cases must have an empty check definition.")
    if draft.confirmation != Confirmation.CONFIRMED:
        errors.append("Confirm the facts explicitly.")
    if not case.companies.exists():
        errors.append("Select at least one company.")
    if case.companies.filter(editorial_saved_at__isnull=True).exists():
        errors.append("Save the related company in the editorial interface first.")
    for company in case.companies.all():
        company.full_clean()
    company_ids = set(case.companies.values_list("id", flat=True))
    if any(p.company_id not in company_ids for p in case.products.all()):
        errors.append("Every product must belong to a selected company.")
    structure = DraftStructure(data={"sources": draft.sources, "actions": draft.actions})
    if not structure.is_valid():
        errors.append(json.dumps(structure.errors, ensure_ascii=False))
        raise ValidationError(errors)
    data = structure.validated_data
    if draft.kind == CaseKind.INTERACTIVE:
        try:
            validate_definition(draft.check_definition, data["sources"])
        except DefinitionError as error:
            errors.append(str(error))
    if draft.discovery_profile:
        from apps.checks.discovery_definition import validate_profile
        from apps.checks.discovery_editorial import current_definition

        try:
            validate_profile(
                draft.discovery_profile,
                current_definition(),
                data["sources"],
                catalogue_snapshot(case),
                draft.check_definition,
            )
        except DefinitionError as error:
            errors.append(str(error))
    read_sources = [s for s in data["sources"] if s["access"] == SourceSnapshot.Access.READ]
    if not read_sources:
        errors.append("At least one source must have been read.")
    for source in data["sources"]:
        if source["access"] in {SourceSnapshot.Access.UNCHECKED, SourceSnapshot.Access.CONFLICT}:
            errors.append("Resolve unchecked or conflicting evidence before publication.")
        if source["access"] == SourceSnapshot.Access.READ and (
            not source.get("read_at") or source["read_at"] > now
        ):
            errors.append("A read source needs its actual, non-future reading time.")
    active = any(a["availability"] == CaseAction.Availability.OPEN for a in data["actions"])
    near = False
    for action in data["actions"]:
        if action["availability"] == CaseAction.Availability.OPEN and not action.get(
            "official_url"
        ):
            errors.append("An available action needs an official URL.")
        for deadline in action["deadlines"]:
            if deadline["source_index"] >= len(data["sources"]):
                errors.append("Deadline source_index is outside the source list.")
                continue
            evidence = data["sources"][deadline["source_index"]]
            if deadline["confirmation"] == Confirmation.CONFIRMED and (
                evidence["access"] != SourceSnapshot.Access.READ or not evidence.get("read_at")
            ):
                errors.append("A confirmed deadline needs read evidence.")
            if action["availability"] == CaseAction.Availability.OPEN:
                if deadline["confirmation"] != Confirmation.CONFIRMED:
                    errors.append("Do not advertise an action with an unconfirmed deadline.")
                if deadline_expired(deadline, now):
                    errors.append("An expired action must be marked closed or unknown.")
                day = (
                    deadline.get("date")
                    or deadline["instant"].astimezone(ZoneInfo(deadline["timezone"])).date()
                )
                near |= day <= now.astimezone(ZoneInfo(deadline["timezone"])).date() + timedelta(
                    days=7
                )
    interval = timedelta(days=1 if near else 7 if active else 30)
    if not draft.review_due_at or not now < draft.review_due_at <= now + interval:
        errors.append(
            "Set the next review within 1 day (near deadline), 7 (active) or 30 (history)."
        )
    if any(s.get("read_at") and s["read_at"] < now - interval for s in read_sources):
        errors.append("Re-read outdated evidence before publication.")
    if errors:
        raise ValidationError(errors)
    return data


@transaction.atomic
def publish_case(*, case_id, actor, expected_fingerprint, reason):
    require_editor(actor)
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("Record a publication reason (1–2000 characters).")
    case = Case.objects.select_for_update().get(pk=case_id)
    try:
        draft = CaseDraft.objects.select_for_update().get(case=case)
    except CaseDraft.DoesNotExist as error:
        raise ValidationError("Create and save a draft first.") from error
    for relation in (case.companies, case.products, case.legal_entities):
        list(relation.select_for_update().order_by("id"))
    payload = draft_payload(case, draft)
    current_fingerprint = fingerprint(payload)
    if expected_fingerprint != current_fingerprint:
        raise ValidationError("The draft or catalogue changed. Review the new preview first.")
    previous = Publication.objects.filter(revision=case.current_revision_id).first()
    if previous and previous.fingerprint == current_fingerprint and not case.withdrawn_at:
        return previous.revision
    now = timezone.now()
    data = validate_publication(case, draft, now)
    from apps.checks.discovery_definition import validate_profile
    from apps.checks.discovery_editorial import compile_profile, current_definition

    discovery = current_definition(locked=True) if draft.discovery_profile else None
    if draft.discovery_profile:
        try:
            validate_profile(
                draft.discovery_profile,
                discovery,
                data["sources"],
                payload["catalogue"],
                draft.check_definition,
            )
        except DefinitionError as error:
            raise ValidationError(str(error)) from error
    source_ids = [uuid.uuid4() for _ in data["sources"]]
    definition = json.loads(json.dumps(draft.check_definition))
    if definition:
        definition["source_ids"] = [str(key) for key in source_ids]
    last = case.revisions.order_by("-number").first()
    revision = CaseRevision.objects.create(
        case=case,
        number=last.number + 1 if last else 1,
        **payload["content"],
        reviewed_by=actor,
        reviewed_at=now,
        review_due_at=draft.review_due_at,
        catalogue_snapshot=json.loads(json.dumps(payload["catalogue"], cls=DjangoJSONEncoder)),
        check_definition=definition,
        discovery_profile=compile_profile(draft.discovery_profile, discovery, source_ids),
    )
    sources = []
    for source_id, source in zip(source_ids, data["sources"], strict=True):
        values = dict(source)
        reference, _ = SourceReference.objects.get_or_create(
            case=case, url=values["url"], publisher=values["publisher"]
        )
        sources.append(
            SourceSnapshot.objects.create(
                id=source_id, revision=revision, source=reference, **values
            )
        )
    for action in data["actions"]:
        values = dict(action)
        deadlines = values.pop("deadlines")
        record = CaseAction.objects.create(revision=revision, **values)
        for deadline in deadlines:
            values = dict(deadline)
            source = sources[values.pop("source_index")]
            ActionDeadline.objects.create(action=record, source=source, **values)
    Publication.objects.create(revision=revision, fingerprint=current_fingerprint, reason=reason)
    case.current_revision = revision
    case.withdrawn_at = None
    case.save(update_fields=["current_revision", "withdrawn_at"])
    EditorialLog.objects.create(
        case=case, revision=revision, actor=actor, kind=EditorialLog.Kind.PUBLISH, reason=reason
    )
    from apps.notifications.service import reconcile_case

    reconcile_case(case)
    return revision


@transaction.atomic
def confirm_event(*, case_id, actor, revision_id, confirmation_key, reason, **content):
    require_editor(actor)
    case = Case.objects.select_for_update().get(pk=case_id)
    previous = CaseEvent.objects.filter(confirmation_key=confirmation_key).first()
    if previous:
        if (
            previous.revision_id != revision_id
            or previous.revision.case_id != case.pk
            or any(getattr(previous, name) != value for name, value in content.items())
        ):
            raise ValidationError("The confirmation key belongs to another event.")
        return previous
    if case.withdrawn_at or case.current_revision_id != revision_id:
        raise ValidationError("The current publication changed or was withdrawn. Review it first.")
    if not Publication.objects.filter(revision_id=revision_id).exists():
        raise ValidationError("Publish a checked revision first.")
    if case.current_revision.review_due_at <= timezone.now():
        raise ValidationError("Review outdated evidence before confirming a new event.")
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("Record the reason for the event.")
    if set(content) != {"title_de", "title_en", "summary_de", "summary_en", "event_date"}:
        raise ValidationError("Supply exactly the bilingual event fields and event date.")
    if any(
        not content[name].strip() for name in ("title_de", "title_en", "summary_de", "summary_en")
    ):
        raise ValidationError("Complete both translations.")
    if content["event_date"] > timezone.localdate():
        raise ValidationError("A confirmed event cannot be in the future.")
    event = CaseEvent.objects.create(
        revision=case.current_revision,
        confirmed_by=actor,
        confirmed_at=timezone.now(),
        confirmation_key=confirmation_key,
        **content,
    )
    EditorialLog.objects.create(
        case=case,
        revision=case.current_revision,
        actor=actor,
        event=event,
        kind=EditorialLog.Kind.EVENT,
        reason=reason,
    )
    from apps.notifications.service import event_confirmed

    event_confirmed(event)
    return event


@transaction.atomic
def withdraw_case(*, case_id, actor, revision_id, reason):
    require_editor(actor)
    case = Case.objects.select_for_update().get(pk=case_id)
    if not reason.strip() or len(reason) > 2000:
        raise ValidationError("Record a withdrawal reason.")
    if case.current_revision_id != revision_id or not revision_id:
        raise ValidationError("The publication changed. Review it first.")
    if not case.withdrawn_at:
        case.withdrawn_at = timezone.now()
        case.save(update_fields=["withdrawn_at"])
        EditorialLog.objects.create(
            case=case,
            revision=case.current_revision,
            actor=actor,
            kind=EditorialLog.Kind.WITHDRAW,
            reason=reason,
        )
    from apps.notifications.service import cancel_case

    cancel_case(case)
    return case
