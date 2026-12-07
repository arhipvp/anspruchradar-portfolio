"""Anonymous, same-origin discovery. All personal state is supplied in bounded POST bodies."""

from django.middleware.csrf import get_token
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.catalogue.public_api import CasePreviewSerializer, ContextSerializer, parameters

from .api import PARAMETERS, CheckErrorSerializer, CheckView, QuestionSerializer, ReasonSerializer
from .discovery_service import RulesChanged, Snapshot, option_context, paginate
from .limits import rate_limit


class DiscoveryInput(serializers.Serializer):
    definition_version = serializers.RegexField(r"^[a-f0-9]{64}$")
    answers = serializers.DictField(child=serializers.JSONField(allow_null=True))


class DiscoveryPageInput(DiscoveryInput):
    limit = serializers.IntegerField(min_value=1, max_value=50, default=20)
    cursor = serializers.CharField(
        max_length=4096, required=False, allow_null=True, allow_blank=True
    )


class DiscoveryOptionsInput(DiscoveryPageInput):
    question_id = serializers.CharField(max_length=48)
    q = serializers.CharField(
        max_length=200, required=False, allow_blank=True, trim_whitespace=False, default=""
    )


class DiscoveryHandoffInput(DiscoveryInput):
    case_id = serializers.UUIDField()
    case_definition_version = serializers.UUIDField()


class DiscoveryOption(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    detail = serializers.CharField(required=False, allow_blank=True)


class DiscoveryQuestion(QuestionSerializer):
    answer_type = serializers.ChoiceField(
        choices=["services", "companies", "bool", "enum", "list", "date", "integer", "decimal"]
    )
    options = DiscoveryOption(many=True)
    options_next = serializers.CharField(allow_null=True)
    selected_options = DiscoveryOption(many=True)


class DiscoveryCandidate(CasePreviewSerializer):
    case_definition_version = serializers.UUIDField()
    selection_state = serializers.ChoiceField(choices=["criteria_match", "needs_clarification"])
    reasons = ReasonSerializer(many=True)
    products = ContextSerializer(many=True)
    legal_entities = ContextSerializer(many=True)


class DiscoveryResponse(serializers.Serializer):
    definition_version = serializers.CharField()
    csrf_token = serializers.CharField()
    configured = serializers.BooleanField()
    state = serializers.ChoiceField(choices=["question", "complete"])
    canonical_answers = serializers.DictField(child=serializers.JSONField(allow_null=True))
    visited_question_ids = serializers.ListField(child=serializers.CharField())
    questions = DiscoveryQuestion(many=True)
    question = DiscoveryQuestion(allow_null=True)
    results = DiscoveryCandidate(many=True)
    next = serializers.CharField(allow_null=True)
    catalogue_notice = serializers.CharField()
    as_of = serializers.DateTimeField()


class DiscoveryOptionsResponse(serializers.Serializer):
    definition_version = serializers.CharField()
    csrf_token = serializers.CharField()
    results = DiscoveryOption(many=True)
    next = serializers.CharField(allow_null=True)
    selected_options = DiscoveryOption(many=True)


class Proposal(serializers.Serializer):
    question_id = serializers.CharField()
    label = serializers.CharField()
    value = serializers.JSONField(allow_null=True)
    source_label = serializers.CharField()
    display_value = serializers.CharField(allow_blank=True)


class DiscoveryHandoffResponse(serializers.Serializer):
    definition_version = serializers.CharField()
    csrf_token = serializers.CharField()
    case_id = serializers.UUIDField()
    case_definition_version = serializers.UUIDField()
    title = serializers.CharField()
    paths = serializers.DictField(child=serializers.CharField())
    proposals = Proposal(many=True)


ERRORS = {code: CheckErrorSerializer for code in (400, 403, 404, 409, 429, 503)}


class DiscoveryView(CheckView):
    http_method_names = ["get", "post", "head", "options"]

    def handle_exception(self, exc):
        if isinstance(exc, RulesChanged):
            return self.error("RULESET_CHANGED", 409)
        return super().handle_exception(exc)

    def read(self, request, serializer_class):
        locale, _ = parameters(request, {"locale"})
        rate_limit(request, "all", namespace="discovery")
        serializer = serializer_class(data=request.data)
        if not isinstance(request.data, dict) or set(request.data) - set(serializer.fields):
            raise ValidationError
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        snapshot = Snapshot()
        if values["definition_version"] != snapshot.version:
            raise RulesChanged
        state = snapshot.evaluate(values["answers"])
        return locale, snapshot, state, values

    def respond(self, request, snapshot, state, locale, *, limit=20, cursor=None):
        node = state["question"]
        if node and cursor:
            raise ValidationError
        answers = state["canonical_answers"]
        questions = (
            {
                item["id"]: item
                for item in snapshot.definition["nodes"]
                if item["type"] == "question"
            }
            if snapshot.definition
            else {}
        )
        return Response(
            {
                "definition_version": snapshot.version,
                "csrf_token": get_token(request),
                "configured": bool(snapshot.definition),
                "state": "question" if node else "complete",
                "canonical_answers": answers,
                "visited_question_ids": state["visited_question_ids"],
                "questions": [
                    snapshot.question(questions[key], answers, locale)
                    for key in state["visited_question_ids"]
                ],
                "question": snapshot.question(node, answers, locale) if node else None,
                **(
                    {"results": [], "next": None}
                    if node
                    else paginate(
                        snapshot.candidates(answers, locale),
                        snapshot.version,
                        answers,
                        locale,
                        "candidates",
                        limit,
                        cursor,
                    )
                ),
                "catalogue_notice": (
                    "Die Auswahl deckt nur geprüfte Profile in unserer begrenzten Datenbank ab. "
                    "Ein leeres Ergebnis schließt andere Rechte nicht aus."
                )
                if locale == "de"
                else (
                    "This selection covers only reviewed profiles in our limited database. "
                    "An empty result does not rule out other rights."
                ),
                "as_of": timezone.now(),
            }
        )

    @extend_schema(
        operation_id="discovery_start",
        parameters=PARAMETERS,
        responses={200: DiscoveryResponse, **ERRORS},
        auth=[],
        tags=["discovery"],
    )
    def get(self, request):
        locale, _ = parameters(request, {"locale"})
        snapshot = Snapshot()
        return self.respond(request, snapshot, snapshot.evaluate({}), locale)

    @extend_schema(
        operation_id="discovery_evaluate",
        parameters=PARAMETERS,
        request=DiscoveryPageInput,
        responses={200: DiscoveryResponse, **ERRORS},
        auth=[],
        tags=["discovery"],
    )
    def post(self, request):
        locale, snapshot, state, values = self.read(request, DiscoveryPageInput)
        return self.respond(
            request, snapshot, state, locale, limit=values["limit"], cursor=values.get("cursor")
        )


class DiscoveryOptionsView(DiscoveryView):
    http_method_names = ["post", "options"]

    @extend_schema(
        operation_id="discovery_options",
        parameters=PARAMETERS,
        request=DiscoveryOptionsInput,
        responses={200: DiscoveryOptionsResponse, **ERRORS},
        auth=[],
        tags=["discovery"],
    )
    def post(self, request):
        locale, snapshot, state, values = self.read(request, DiscoveryOptionsInput)
        key = values["question_id"]
        if key not in {"services", "companies"} or key not in state["visited_question_ids"]:
            raise ValidationError
        node = next(item for item in snapshot.definition["nodes"] if item["id"] == key)
        rows = snapshot.option_rows(node, state["canonical_answers"], locale, values["q"])
        selected = set(state["canonical_answers"].get(key) or [])
        return Response(
            {
                "definition_version": snapshot.version,
                "csrf_token": get_token(request),
                "selected_options": [
                    row
                    for row in snapshot.option_rows(node, state["canonical_answers"], locale, "")
                    if row["value"] in selected
                ],
                **paginate(
                    rows,
                    snapshot.version,
                    option_context(key, state["canonical_answers"]),
                    locale,
                    {"question_id": key, "q": values["q"]},
                    values["limit"],
                    values.get("cursor"),
                ),
            }
        )


class DiscoveryHandoffView(DiscoveryView):
    http_method_names = ["post", "options"]

    @extend_schema(
        operation_id="discovery_handoff",
        parameters=PARAMETERS,
        request=DiscoveryHandoffInput,
        responses={200: DiscoveryHandoffResponse, **ERRORS},
        auth=[],
        tags=["discovery"],
    )
    def post(self, request):
        locale, snapshot, state, values = self.read(request, DiscoveryHandoffInput)
        return Response(
            {
                "definition_version": snapshot.version,
                "csrf_token": get_token(request),
                **snapshot.handoff(
                    values["case_id"], values["case_definition_version"], state, locale
                ),
            }
        )
