"""Same-origin, CSRF protected, stateless guest checks."""

from io import BytesIO
from uuid import UUID

from django.middleware.csrf import get_token
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.authentication import BaseAuthentication, SessionAuthentication
from rest_framework.exceptions import ParseError, PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.catalogue.public_api import (
    ActionSerializer,
    ErrorSerializer,
    PublicView,
    SourceSerializer,
    action_dto,
    cases,
    freshness,
    parameters,
)

from .definitions import validate_definition
from .engine import evaluate
from .limits import RateLimited, Unavailable, rate_limit
from .values import AnswerError, DefinitionError


class AnonymousCsrf(BaseAuthentication):
    def authenticate(self, request):
        if request.method == "POST":
            SessionAuthentication().enforce_csrf(request)
        return None


class BoundedJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        data = stream.read(32769)
        if len(data) > 32768:
            raise ParseError
        try:
            return super().parse(BytesIO(data), media_type, parser_context)
        except RecursionError as error:
            raise ParseError from error


class CheckInputSerializer(serializers.Serializer):
    definition_version = serializers.UUIDField()
    mode = serializers.ChoiceField(choices=["check", "estimate"])
    answers = serializers.DictField(child=serializers.JSONField(allow_null=True))


class OptionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()


class QuestionSerializer(serializers.Serializer):
    id = serializers.CharField()
    answer_type = serializers.ChoiceField(
        choices=["bool", "enum", "list", "date", "integer", "decimal"]
    )
    label = serializers.CharField()
    help = serializers.CharField()
    options = OptionSerializer(many=True)
    minimum = serializers.CharField(allow_null=True)
    maximum = serializers.CharField(allow_null=True)
    scale = serializers.IntegerField(allow_null=True)


class ReasonSerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=["true", "false", "unknown"])
    text = serializers.CharField()
    sources = SourceSerializer(many=True)


class EstimateSerializer(serializers.Serializer):
    amount_minor = serializers.IntegerField()
    currency = serializers.ChoiceField(choices=["EUR"])
    method = serializers.CharField()
    label = serializers.CharField()
    period = serializers.CharField()
    assumptions = serializers.CharField()
    sources = SourceSerializer(many=True)


class CheckResultSerializer(serializers.Serializer):
    outcome = serializers.ChoiceField(
        choices=["preliminary_match", "not_match", "insufficient_data"]
    )
    explanation = serializers.CharField()
    reasons = ReasonSerializer(many=True)
    source_freshness = serializers.ChoiceField(choices=["fresh", "stale", "unknown"])
    process_status = serializers.CharField()
    reviewed_at = serializers.DateTimeField(allow_null=True)
    as_of = serializers.DateTimeField()
    next_step = serializers.CharField()
    limitations = serializers.CharField()
    actions = ActionSerializer(many=True)
    sources = SourceSerializer(many=True)
    estimate_available = serializers.BooleanField()
    estimate = EstimateSerializer(allow_null=True)
    estimate_note = serializers.CharField(allow_null=True)


class CheckResponseSerializer(serializers.Serializer):
    definition_version = serializers.UUIDField()
    revision_number = serializers.IntegerField()
    csrf_token = serializers.CharField()
    mode = serializers.ChoiceField(choices=["check", "estimate"])
    state = serializers.ChoiceField(choices=["question", "complete"])
    canonical_answers = serializers.DictField(child=serializers.JSONField(allow_null=True))
    visited_question_ids = serializers.ListField(child=serializers.CharField())
    questions = QuestionSerializer(many=True)
    question = QuestionSerializer(allow_null=True)
    result = CheckResultSerializer(allow_null=True)


class CheckErrorSerializer(ErrorSerializer):
    field_errors = serializers.DictField(child=serializers.CharField(), required=False)


RESPONSES = {
    200: CheckResponseSerializer,
    **{code: CheckErrorSerializer for code in (400, 403, 404, 409, 429, 503)},
}
PARAMETERS = [OpenApiParameter("locale", str, enum=["de", "en"], description="Defaults to de.")]


def source_dto(source):
    return {
        key: getattr(source, key)
        for key in ("url", "publisher", "access", "read_at", "page_date", "event_date")
    }


def question_dto(question, locale):
    return {
        "id": question["id"],
        "answer_type": question["answer_type"],
        "label": question["label"][locale],
        "help": question["help"][locale],
        "options": [
            {"value": item["value"], "label": item["label"][locale]}
            for item in question.get("options", [])
        ],
        "minimum": str(question["min"]) if "min" in question else None,
        "maximum": str(question["max"]) if "max" in question else None,
        "scale": question.get("scale"),
    }


class CheckView(PublicView):
    authentication_classes = [AnonymousCsrf]
    parser_classes = [BoundedJSONParser]

    def error(self, code, status, field_errors=None):
        locale = self.request.query_params.get("locale", "de")
        messages = {
            "de": {
                400: "Bitte prüfen Sie Ihre Angaben.",
                403: "Die Sicherheitsprüfung ist fehlgeschlagen. Laden Sie die Prüfung erneut.",
                409: (
                    "Die veröffentlichten Bedingungen haben sich geändert. "
                    "Starten Sie die Prüfung neu."
                ),
                429: "Zu viele Anfragen. Bitte warten Sie eine Minute.",
                503: "Die Prüfung ist vorübergehend nicht erreichbar.",
            },
            "en": {
                400: "Please check your answers.",
                403: "The security check failed. Reload the check.",
                409: "The published conditions have changed. Restart the check.",
                429: "Too many requests. Please wait one minute.",
                503: "The check is temporarily unavailable.",
            },
        }
        payload = {
            "code": code,
            "message": messages.get(locale, messages["de"])[status],
            "request_id": getattr(self.request, "request_id", ""),
        }
        if field_errors:
            payload["field_errors"] = field_errors
        return Response(
            payload, status=status, headers={"Retry-After": "60"} if status == 429 else None
        )

    def handle_exception(self, exc):
        if isinstance(exc, PermissionDenied):
            return self.error("CSRF_FAILED", 403)
        if isinstance(exc, RateLimited):
            return self.error("RATE_LIMITED", 429)
        if isinstance(exc, (Unavailable, DefinitionError)):
            return self.error("SERVICE_UNAVAILABLE", 503)
        if isinstance(exc, AnswerError):
            return self.error(
                "INVALID_ANSWER", 400, {exc.question_id: "invalid"} if exc.question_id else None
            )
        if isinstance(exc, (ValidationError, ParseError)):
            return self.error("INVALID_REQUEST", 400)
        return super().handle_exception(exc)

    def load(self, request, id):
        locale, _ = parameters(request, {"locale"})
        case = cases().filter(current_revision__kind="interactive").get(pk=id)
        revision = case.current_revision
        definition = revision.check_definition
        if not isinstance(definition, dict):
            raise Unavailable
        ids = definition.get("source_ids")
        if (
            not isinstance(ids, list)
            or not 1 <= len(ids) <= 20
            or not all(isinstance(key, str) for key in ids)
        ):
            raise Unavailable
        mapping = {str(source.pk): source for source in revision.sources.all()}
        try:
            sources = [mapping[key] for key in ids]
            validate_definition(definition, sources, published=True, run_tests=False)
        except (KeyError, TypeError) as error:
            raise Unavailable from error
        return locale, revision, definition, sources

    @extend_schema(
        parameters=PARAMETERS,
        responses=RESPONSES,
        auth=[],
        tags=["checks"],
        operation_id="case_check_start",
    )
    def get(self, request, id):
        locale, revision, definition, sources = self.load(request, id)
        return self.respond(request, revision, definition, sources, locale, {}, "check")

    @extend_schema(
        parameters=PARAMETERS,
        request=CheckInputSerializer,
        responses=RESPONSES,
        auth=[],
        tags=["checks"],
        operation_id="case_check_evaluate",
    )
    def post(self, request, id):
        locale, revision, definition, sources = self.load(request, id)
        rate_limit(request, id)
        data = request.data
        if not isinstance(data, dict) or set(data) != {"definition_version", "mode", "answers"}:
            raise ValidationError
        serializer = CheckInputSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["definition_version"] != UUID(str(revision.pk)):
            return self.error("RULESET_CHANGED", 409)
        return self.respond(
            request, revision, definition, sources, locale, data["answers"], data["mode"]
        )

    def respond(self, request, revision, definition, sources, locale, answers, mode):
        now = timezone.now()
        fresh = freshness(revision, now)
        # Never ask monetary questions using stale evidence.
        effective_mode = mode if fresh == "fresh" else "check"
        result = evaluate(definition, answers, effective_mode)
        nodes = {node["id"]: node for node in definition["nodes"]}
        question = result["question"]
        dto = {
            "definition_version": revision.pk,
            "revision_number": revision.number,
            "csrf_token": get_token(request),
            "mode": effective_mode,
            "state": "question" if question else "complete",
            "canonical_answers": result["canonical_answers"],
            "visited_question_ids": result["visited_question_ids"],
            "questions": [
                question_dto(nodes[key], locale) for key in result["visited_question_ids"]
            ],
            "question": question_dto(question, locale) if question else None,
            "result": None,
        }
        if question:
            return Response(dto)

        def refs(indexes):
            return [source_dto(sources[index]) for index in indexes]

        config, amount = definition.get("estimate"), result["estimate_minor"]
        estimate = None
        if config and amount is not None and fresh == "fresh":
            estimate = {
                "amount_minor": amount,
                "currency": "EUR",
                "method": config["method"],
                **{name: config[name][locale] for name in ("label", "period", "assumptions")},
                "sources": refs(config["source_indexes"]),
            }
        dto["result"] = {
            "outcome": result["outcome"] if fresh == "fresh" else "insufficient_data",
            "explanation": result["terminal"]["explanation"][locale]
            if fresh == "fresh"
            else (
                "Die Quellenprüfung ist nicht aktuell. Eine aktuelle Einordnung ist nicht möglich."
                if locale == "de"
                else "The source review is not current. A current assessment is unavailable."
            ),
            "reasons": [
                {
                    "state": reason["state"],
                    "text": reason["node"]["explanation"][locale],
                    "sources": refs(reason["node"]["source_indexes"]),
                }
                for reason in result["reasons"]
            ],
            "source_freshness": fresh,
            "process_status": revision.process_status,
            "reviewed_at": revision.reviewed_at,
            "as_of": now,
            "next_step": getattr(revision, "next_step_" + locale),
            "limitations": getattr(revision, "limitations_" + locale),
            "actions": [
                action_dto(action, locale, fresh, now) for action in revision.actions.all()
            ],
            "sources": refs(range(len(sources))),
            "estimate_available": bool(config)
            and result["outcome"] == "preliminary_match"
            and fresh == "fresh",
            "estimate": estimate,
            "estimate_note": (
                result["estimate_node"]["explanation"][locale]
                if result["estimate_node"]
                and (estimate is not None or not result["estimate_node"]["supported"])
                else (
                    "Aus diesen Angaben ist keine Schätzung möglich."
                    if locale == "de"
                    else "No estimate can be made from these inputs."
                )
                if result["estimate_node"]
                else None
            ),
        }
        return Response(dto)
