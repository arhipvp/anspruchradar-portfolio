"""One materialized public catalogue view supplies both the version and evaluation."""

import hashlib
import json

from django.core import signing
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import NotFound, ValidationError

from apps.catalogue.models import normalize_alias
from apps.catalogue.public_api import case_dto, cases, companies

from .api import question_dto, source_dto
from .discovery_definition import (
    SELECTORS,
    criteria_state,
    scalar_questions,
    validate_discovery,
    validate_profile,
)
from .discovery_engine import traverse
from .engine import truth
from .limits import Unavailable
from .models import DiscoveryDraft
from .semantics import compatible
from .values import AnswerError, DefinitionError, value_for


class RulesChanged(Exception):
    pass


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def option_context(question_id, answers):
    # Choices do not change their own option domain. Only the preceding service
    # selection affects company options, so selecting a row keeps its cursor valid.
    return {"services": answers["services"]} if question_id == "companies" else {}


class Snapshot:
    def __init__(self):
        draft = (
            DiscoveryDraft.objects.filter(current_revision__publication__isnull=False)
            .select_related("current_revision")
            .first()
        )
        self.definition = draft.current_revision.definition if draft else None
        try:
            if draft:
                validate_discovery(self.definition, run_tests=False)
        except (KeyError, TypeError, ValueError, DefinitionError) as error:
            raise Unavailable from error
        self.services = self.definition["services"] if draft else []
        self.companies, self.cases = {}, {}
        for company in companies().prefetch_related("categories").order_by("pk"):
            self.companies[str(company.pk)] = {
                "id": str(company.pk),
                "name": company.name,
                "aliases": sorted(alias.normalized_name for alias in company.aliases.all()),
                "products": sorted(product.normalized_name for product in company.products.all()),
                "details": " · ".join(
                    sorted(
                        {
                            product.name
                            + (" / " + product.legal_entity.name if product.legal_entity else "")
                            for product in company.products.all()
                        }
                    )
                ),
                "services": sorted(str(category.pk) for category in company.categories.all()),
            }
        self.membership = {key: set(row["services"]) for key, row in self.companies.items()}
        try:
            if self.definition:
                validate_discovery(self.definition, run_tests=False)
                for case in cases().order_by("pk"):
                    revision, profile = (
                        case.current_revision,
                        case.current_revision.discovery_profile,
                    )
                    if not profile:
                        continue
                    mapping = {str(source.pk): source for source in revision.sources.all()}
                    evidence = [mapping[key] for key in profile["source_ids"]]
                    validate_profile(
                        profile,
                        self.definition,
                        evidence,
                        revision.catalogue_snapshot,
                        revision.check_definition,
                        published=True,
                        run_tests=False,
                    )
                    if not set(profile["company_ids"]) <= set(self.companies):
                        continue
                    self.cases[str(case.pk)] = {
                        "case": case,
                        "revision": revision,
                        "profile": profile,
                        "sources": evidence,
                    }
                    for key in profile["company_ids"]:
                        self.membership[key].update(profile["service_ids"])
        except (KeyError, TypeError, ValueError, DefinitionError) as error:
            raise Unavailable from error
        self.version = digest(
            [
                str(draft.current_revision_id) if draft else None,
                list(self.companies.values()),
                [(key, str(row["revision"].pk)) for key, row in self.cases.items()],
            ]
        )

    def company_ids(self, services):
        return (
            set(self.companies)
            if services is None
            else {
                key
                for key, values in self.membership.items()
                if not values or set(services) & values
            }
        )

    def evaluate(self, answers):
        if not self.definition:
            if answers != {}:
                raise AnswerError(None)
            return {"question": None, "canonical_answers": {}, "visited_question_ids": []}
        selected = answers.get("services") if isinstance(answers, dict) else None
        valid = (
            selected is None
            or isinstance(selected, list)
            and all(isinstance(key, str) for key in selected)
        )
        domains = {
            "services": {row["id"] for row in self.services},
            "companies": self.company_ids(selected) if valid else set(self.companies),
        }
        if isinstance(answers, dict) and selected and valid:
            chosen = answers.get("companies")
            if (
                isinstance(chosen, list)
                and all(isinstance(key, str) and key in self.companies for key in chosen)
                and set(chosen) - domains["companies"]
            ):
                answers = {key: value for key, value in answers.items() if key != "companies"}
        return traverse(self.definition, answers, domains)

    def candidates(self, answers, locale):
        services, selected = answers.get("services"), answers.get("companies")
        if services == [] or selected == []:
            return []
        questions = scalar_questions(self.definition) if self.definition else {}
        result = []
        for row in self.cases.values():
            profile = row["profile"]
            if services is not None and not set(services) & set(profile["service_ids"]):
                continue
            if selected is not None and not set(selected) & set(profile["company_ids"]):
                continue
            match = criteria_state(profile, answers, questions)
            if match is False:
                continue
            scope_unknown = services is None or selected is None
            unknown = scope_unknown or match is None
            reasons = [
                {
                    "state": "unknown" if services is None or selected is None else "true",
                    "text": (
                        "Die Auswahl ist teilweise unbekannt; der veröffentlichte Kontext "
                        "bleibt ein Kandidat."
                        if scope_unknown
                        else "Die ausgewählten Dienste und Marken gehören zum veröffentlichten "
                        "Kontext. Das bestätigt keinen Vertrag."
                    )
                    if locale == "de"
                    else (
                        "Part of the selection is unknown; "
                        "the published context remains a candidate."
                        if scope_unknown
                        else "The selected services and brands belong to the published context. "
                        "This does not confirm a contract."
                    ),
                    "sources": [],
                }
            ]
            for rule in profile["criteria"]:
                state = truth(rule["condition"], answers, questions)
                reasons.append(
                    {
                        "state": "unknown" if state is None else "true" if state else "false",
                        "text": rule["explanation"][locale],
                        "sources": [
                            source_dto(row["sources"][index]) for index in rule["source_indexes"]
                        ],
                    }
                )
            dto = case_dto(row["case"], locale)
            dto["companies"] = [
                company
                for company in dto["companies"]
                if str(company["id"]) in profile["company_ids"]
            ]
            context = row["revision"].catalogue_snapshot
            result.append(
                {
                    **dto,
                    "case_definition_version": row["revision"].pk,
                    "selection_state": "needs_clarification" if unknown else "criteria_match",
                    "reasons": reasons,
                    **{
                        name: [
                            {"id": item["id"], "name": item["name"]}
                            for item in context[name]
                            if not profile[ids] or str(item["id"]) in profile[ids]
                        ]
                        for name, ids in (
                            ("products", "product_ids"),
                            ("legal_entities", "legal_entity_ids"),
                        )
                    },
                }
            )
        return sorted(
            result,
            key=lambda row: (
                row["selection_state"] != "criteria_match",
                normalize_alias(row["title"]),
                str(row["id"]),
            ),
        )

    def option_rows(self, node, answers, locale, query):
        text = normalize_alias(query)
        if node["id"] == "services":
            values = [
                {"value": row["id"], "label": row["label"][locale], "detail": ""}
                for row in self.services
            ]
            return sorted(
                [row for row in values if text in normalize_alias(row["label"])],
                key=lambda row: (normalize_alias(row["label"]), row["value"]),
            )
        allowed = self.company_ids(answers.get("services"))
        rows = []
        for key in allowed:
            company = self.companies[key]
            groups = [[normalize_alias(company["name"])], company["aliases"], company["products"]]
            rank = (
                0
                if not text
                else min(
                    (
                        position * 3 + group
                        for position, operation in enumerate(
                            (lambda a: a == text, lambda a: a.startswith(text), lambda a: text in a)
                        )
                        for group, values in enumerate(groups)
                        if any(operation(value) for value in values)
                    ),
                    default=9,
                )
            )
            if rank < 9:
                rows.append(
                    (
                        rank,
                        normalize_alias(company["name"]),
                        key,
                        {"value": key, "label": company["name"], "detail": company["details"]},
                    )
                )
        return [row[3] for row in sorted(rows, key=lambda row: row[:3])]

    def question(self, node, answers, locale):
        if node["id"] not in SELECTORS:
            return {**question_dto(node, locale), "options_next": None, "selected_options": []}
        rows = self.option_rows(node, answers, locale, "")
        selected = set(answers.get(node["id"]) or [])
        return {
            "id": node["id"],
            "answer_type": node["answer_type"],
            "label": node["label"][locale],
            "help": node["help"][locale],
            "minimum": None,
            "maximum": None,
            "scale": None,
            **paginate(
                rows,
                self.version,
                option_context(node["id"], answers),
                locale,
                {"question_id": node["id"], "q": ""},
                20,
                None,
                "options",
            ),
            "selected_options": [row for row in rows if row["value"] in selected],
        }

    def handoff(self, case_id, target_version, state, locale):
        if state["question"] is not None:
            raise ValidationError
        if not any(
            str(row["id"]) == str(case_id)
            for row in self.candidates(state["canonical_answers"], locale)
        ):
            raise NotFound
        row = self.cases[str(case_id)]
        revision = row["revision"]
        if str(revision.pk) != str(target_version):
            raise RulesChanged
        if revision.kind != "interactive":
            raise NotFound
        questions = scalar_questions(self.definition)
        targets = {
            node["id"]: node
            for node in revision.check_definition["nodes"]
            if node["type"] == "question"
        }
        proposals = []
        for mapping in row["profile"]["prefill"]:
            key, target_id = mapping["from_question"], mapping["to_question"]
            if key not in state["canonical_answers"] or not compatible(
                questions[key], targets[target_id]
            ):
                continue
            raw = state["canonical_answers"][key]
            try:
                value_for(targets[target_id], raw)
            except AnswerError:
                continue
            proposals.append(
                {
                    "question_id": target_id,
                    "label": targets[target_id]["label"][locale],
                    "value": raw,
                    "source_label": questions[key]["label"][locale],
                    "display_value": display_answer(targets[target_id], raw, locale),
                }
            )
        dto = case_dto(row["case"], locale)
        return {
            "case_id": case_id,
            "case_definition_version": revision.pk,
            "title": dto["title"],
            "paths": dto["paths"],
            "proposals": proposals,
        }


def display_answer(question, value, locale):
    if value is None:
        return "Ich weiß es nicht" if locale == "de" else "I do not know"
    if type(value) is bool:
        return ("Ja" if value else "Nein") if locale == "de" else ("Yes" if value else "No")
    options = {row["value"]: row["label"][locale] for row in question.get("options", [])}
    if isinstance(value, list):
        return ", ".join(options[key] for key in value)
    return options.get(value, str(value))


def paginate(rows, version, answers, locale, scope, limit, cursor, field="results"):
    context = salted_hmac(
        "discovery-page-scope-v1",
        json.dumps([version, answers, locale, scope, limit], sort_keys=True),
        algorithm="sha256",
    ).hexdigest()
    offset = 0
    if cursor:
        try:
            data = signing.loads(cursor, salt="discovery-cursor-v1", max_age=3600)
            offset = data["offset"]
            if (
                data["context"] != context
                or type(offset) is not int
                or not 0 <= offset <= len(rows)
            ):
                raise ValueError
        except (signing.BadSignature, KeyError, TypeError, ValueError) as error:
            raise ValidationError from error
    end = offset + limit
    next_cursor = (
        signing.dumps({"context": context, "offset": end}, salt="discovery-cursor-v1")
        if end < len(rows)
        else None
    )
    return {field: rows[offset:end], "options_next" if field == "options" else "next": next_cursor}
