"""Owner-only saves capture server results; reading a snapshot never recomputes it."""

import copy
import hashlib
import json
import re

from django.contrib.auth import get_user_model
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.catalogue.public_api import case_dto, cases, freshness

from .api import CheckView
from .crypto import decrypt, encrypt
from .discovery_definition import SELECTORS, scalar_questions
from .discovery_service import RulesChanged, Snapshot, display_answer, paginate
from .models import SavedCheck, SaveReceipt
from .semantics import compatible
from .values import AnswerError, value_for


class Conflict(APIException):
    status_code = 409
    default_code = "REVISION_CONFLICT"


def token_version(request):
    match = re.fullmatch(r'"([1-9][0-9]{0,9})"', request.headers.get("If-Match", ""))
    if not match:
        raise ValidationError
    return int(match[1])


def owned(user, pk, *, lock=False):
    query = SavedCheck.objects.select_for_update() if lock else SavedCheck.objects
    row = query.filter(pk=pk, owner=user).first()
    if row is None:
        raise NotFound
    return row


def payload(row):
    data = decrypt(row.ciphertext)
    if row.payload_version != 1 or not isinstance(data, dict) or data.get("schema_version") != 1:
        from .limits import Unavailable

        raise Unavailable
    return data


def compute(request, values):
    responses = {}
    if values["flow"] == "case":
        if not values.get("case_id"):
            raise ValidationError
        _, revision, definition, sources = CheckView().load(request, values["case_id"])
        if str(revision.pk) != values["definition_version"]:
            raise RulesChanged
        for locale in ("de", "en"):
            responses[locale] = (
                CheckView()
                .respond(
                    request,
                    revision,
                    definition,
                    sources,
                    locale,
                    values["answers"],
                    values["mode"],
                )
                .data
            )
        title = {locale: getattr(revision, "title_" + locale) for locale in ("de", "en")}
    else:
        if values.get("case_id") is not None or values["mode"] != "check":
            raise ValidationError
        snapshot = Snapshot()
        if snapshot.version != values["definition_version"]:
            raise RulesChanged
        if not snapshot.definition:
            raise NotFound
        definition = snapshot.definition
        state = snapshot.evaluate(values["answers"])
        for locale in ("de", "en"):
            nodes = scalar_questions(definition)
            nodes.update(
                {node["id"]: node for node in definition["nodes"] if node["id"] in SELECTORS}
            )
            responses[locale] = {
                "definition_version": snapshot.version,
                "configured": True,
                "state": "question" if state["question"] else "complete",
                "canonical_answers": state["canonical_answers"],
                "visited_question_ids": state["visited_question_ids"],
                "questions": [
                    snapshot.question(nodes[key], state["canonical_answers"], locale)
                    for key in state["visited_question_ids"]
                ],
                "question": snapshot.question(state["question"], state["canonical_answers"], locale)
                if state["question"]
                else None,
                "results": []
                if state["question"]
                else snapshot.candidates(state["canonical_answers"], locale),
                "next": None,
                "as_of": timezone.now(),
            }
        title = {"de": "Allgemeine Fallsuche", "en": "General case finder"}
    for response in responses.values():
        response.pop("csrf_token", None)
    data = {
        "schema_version": 1,
        "title": title,
        "definition": definition,
        "responses": responses,
        "mode": responses["de"].get("mode", "check"),
        "answers": responses["de"]["canonical_answers"],
    }
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder)), (
        "draft" if responses["de"]["state"] == "question" else "completed"
    )


@transaction.atomic
def create(request, values, key):
    get_user_model().objects.select_for_update().get(pk=request.user.pk)
    intent = hashlib.sha256(
        json.dumps(values, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    receipt = SaveReceipt.objects.filter(owner=request.user, key=key).first()
    if receipt:
        if decrypt(receipt.ciphertext) != {"intent": intent} or not receipt.saved_id:
            raise Conflict
        return owned(request.user, receipt.saved_id), False
    data, status = compute(request, values)
    key_id, ciphertext = encrypt(data)
    row = SavedCheck.objects.create(
        owner=request.user,
        flow=values["flow"],
        case_id=values.get("case_id"),
        definition_version=values["definition_version"],
        status=status,
        key_id=key_id,
        ciphertext=ciphertext,
    )
    key_id, ciphertext = encrypt({"intent": intent})
    SaveReceipt.objects.create(
        owner=request.user, key=key, saved=row, key_id=key_id, ciphertext=ciphertext
    )
    return row, True


@transaction.atomic
def update(request, pk, values):
    row = owned(request.user, pk, lock=True)
    if token_version(request) != row.record_version:
        raise Conflict
    if values["flow"] != row.flow or str(values.get("case_id")) != str(row.case_id):
        raise ValidationError
    if values["definition_version"] != row.definition_version:
        raise RulesChanged
    data, status = compute(request, values)
    if row.status == "completed" and status == "draft":
        raise Conflict("Save unfinished changes as a new draft.", code="DRAFT_COPY_REQUIRED")
    row.key_id, row.ciphertext = encrypt(data)
    row.status, row.record_version = status, row.record_version + 1
    row.save(update_fields=["key_id", "ciphertext", "status", "record_version", "updated_at"])
    return row


@transaction.atomic
def delete(request, pk):
    row = owned(request.user, pk, lock=True)
    if token_version(request) != row.record_version:
        raise Conflict
    from apps.privacy.service import record

    record(request.user.pk, "saved", row.pk, version=row.record_version)
    row.delete()


def current(row, data):
    if row.flow == "case":
        case = cases().filter(pk=row.case_id).first()
        if not case:
            return {"available": False, "changed": True, "freshness": "unknown"}
        return {
            "available": True,
            "check_available": bool(case.current_revision.check_definition)
            and case.current_revision.kind == "interactive",
            "changed": str(case.current_revision_id) != row.definition_version,
            "freshness": freshness(case.current_revision, timezone.now()),
            "action_states": [action["state"] for action in case_dto(case, "de")["actions"]],
            "process_status": case.current_revision.process_status,
            "paths": {"de": f"/de/faelle/{case.slug_de}/", "en": f"/en/cases/{case.slug_en}/"},
        }
    snapshot = Snapshot()
    public = {
        str(case.pk): case
        for case in cases().filter(
            pk__in=[candidate["id"] for candidate in data["responses"]["de"]["results"]]
        )
    }
    states = {}
    for candidate in data["responses"]["de"]["results"]:
        live = public.get(candidate["id"])
        states[candidate["id"]] = (
            {
                "available": True,
                "in_discovery": candidate["id"] in snapshot.cases,
                "changed": str(live.current_revision_id) != candidate["case_definition_version"],
                "freshness": freshness(live.current_revision, timezone.now()),
                "process_status": live.current_revision.process_status,
                "action_states": [action["state"] for action in case_dto(live, "de")["actions"]],
            }
            if live
            else {"available": False}
        )
    return {
        "available": bool(snapshot.definition),
        "changed": snapshot.version != row.definition_version,
        "freshness": "unknown",
        "candidate_states": states,
        "paths": {"de": "/de/fallfinder/", "en": "/en/find-cases/"},
    }


def metadata(row, locale, data=None):
    data = data or payload(row)
    return {
        "id": row.pk,
        "flow": row.flow,
        "case_id": row.case_id,
        "definition_version": row.definition_version,
        "record_version": row.record_version,
        "payload_version": row.payload_version,
        "status": row.status,
        "title": data["title"][locale],
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def detail(row, locale, limit=20, cursor=None):
    data = payload(row)
    response = copy.deepcopy(data["responses"][locale])
    if row.flow == "discovery":
        response.update(
            paginate(
                response["results"],
                f"{row.pk}:{row.record_version}",
                {},
                locale,
                "saved",
                limit,
                cursor,
            )
        )
    elif cursor:
        raise ValidationError
    return {
        **metadata(row, locale, data),
        "historical": response,
        "current": current(row, data),
        "mode": data["mode"],
        "answers": data["answers"],
    }


def recheck(request, row, locale, expected_version=None):
    data = payload(row)
    if row.flow == "case":
        _, revision, definition, sources = CheckView().load(request, row.case_id)
        version = str(revision.pk)

        def validate(answers):
            return (
                CheckView()
                .respond(request, revision, definition, sources, locale, answers, "check")
                .data
            )
    else:
        snapshot = Snapshot()
        if not snapshot.definition:
            raise NotFound
        definition, version = snapshot.definition, snapshot.version
        validate = snapshot.evaluate
    if expected_version is not None and expected_version != version:
        raise RulesChanged
    source = {
        node["id"]: node for node in data["definition"]["nodes"] if node["type"] == "question"
    }
    targets = [node for node in definition["nodes"] if node["type"] == "question"]
    proposed = {}
    for target in targets:
        candidates = [node for node in source.values() if compatible(node, target)]
        if row.flow == "discovery" and target["id"] in SELECTORS:
            key = target["id"]
            value = data["answers"].get(key)
            domain = (
                {item["id"] for item in snapshot.services}
                if key == "services"
                else set(snapshot.companies)
            )
            if key in data["answers"] and (
                value is None or isinstance(value, list) and set(value) <= domain
            ):
                proposed[key] = value
        elif len(candidates) == 1 and candidates[0]["id"] in data["answers"]:
            node = candidates[0]
            try:
                value_for(target, data["answers"][node["id"]])
            except AnswerError:
                continue
            proposed[target["id"]] = data["answers"][node["id"]]
    canonical = validate(proposed)["canonical_answers"]

    def display(node):
        value = canonical[node["id"]]
        if row.flow == "discovery" and node["id"] in SELECTORS:
            if value is None:
                return "Weiß ich nicht" if locale == "de" else "I do not know"
            if not value:
                return "Keine Auswahl" if locale == "de" else "No selection"
            options = {
                item["value"]: item["label"]
                for item in snapshot.option_rows(node, canonical, locale, "")
            }
            return ", ".join(options[key] for key in value)
        return display_answer(node, value, locale)

    return {
        "definition_version": version,
        "record_version": row.record_version,
        "flow": row.flow,
        "case_id": row.case_id,
        "answers": canonical,
        "proposals": [
            {
                "question_id": node["id"],
                "label": node["label"][locale],
                "value": canonical[node["id"]],
                "display_value": display(node),
            }
            for node in targets
            if node["id"] in canonical
        ],
        "paths": current(row, data).get("paths", {}),
    }
