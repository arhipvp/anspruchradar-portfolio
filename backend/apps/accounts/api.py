"""Closed, verified-owner APIs. No private values belong to a public catalogue DTO."""

from uuid import UUID

from allauth.account.models import EmailAddress
from django.conf import settings
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from drf_spectacular.authentication import SessionScheme
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import (
    NotAuthenticated,
    NotFound,
    ParseError,
    PermissionDenied,
    ValidationError,
)
from rest_framework.response import Response

from apps.catalogue.public_api import (
    CompanyContextSerializer,
    ErrorSerializer,
    PublicView,
    companies,
    page,
    parameters,
)
from apps.checks.api import BoundedJSONParser
from apps.checks.discovery_service import RulesChanged
from apps.checks.limits import RateLimited, Unavailable, rate_limit
from apps.checks.models import SavedCheck
from apps.checks.saved_service import (
    Conflict,
    create,
    delete,
    detail,
    metadata,
    owned,
    recheck,
    token_version,
    update,
)

from .models import Preference, Watch


class BrowserSession(SessionAuthentication):
    def authenticate_header(self, request):
        return "Session"


class BrowserSessionScheme(SessionScheme):
    target_class = BrowserSession


class PrivateView(PublicView):
    authentication_classes = [BrowserSession]
    parser_classes = [BoundedJSONParser]

    def dispatch(self, request, *args, **kwargs):
        response = None
        try:
            with transaction.atomic():
                response = super().dispatch(request, *args, **kwargs)
                if response.status_code >= 500:
                    transaction.set_rollback(True)
                return response
        except (DatabaseError, OSError):
            if response is not None and response.streaming:
                response.close()
            response = JsonResponse(
                {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Please check again.",
                    "request_id": getattr(request, "request_id", ""),
                },
                status=503,
            )
            response["Cache-Control"] = "private, no-store"
            return response

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not settings.ENABLE_LOCAL_ACCOUNTS:
            raise NotFound
        if not request.user.is_authenticated:
            raise NotAuthenticated
        if not EmailAddress.objects.filter(
            user=request.user, email__iexact=request.user.email, verified=True
        ).exists():
            raise PermissionDenied("EMAIL_UNVERIFIED", code="EMAIL_UNVERIFIED")
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            from apps.privacy.service import active_owner

            request.user = active_owner(request.user.pk)
            rate_limit(request, request.user.pk, namespace="private")
            if request.method == "DELETE" and request.data != {}:
                raise ValidationError

    def handle_exception(self, exc):
        if isinstance(exc, ParseError):
            status, code = 400, "INVALID_REQUEST"
        elif isinstance(exc, NotAuthenticated):
            status, code = 401, "AUTH_REQUIRED"
        elif isinstance(exc, PermissionDenied):
            status, code = (
                403,
                "EMAIL_UNVERIFIED" if exc.get_codes() == "EMAIL_UNVERIFIED" else "CSRF_FAILED",
            )
        elif isinstance(exc, (Conflict, RulesChanged)):
            status, code = (
                409,
                "RULESET_CHANGED" if isinstance(exc, RulesChanged) else str(exc.get_codes()),
            )
        elif isinstance(exc, RateLimited):
            status, code = 429, "RATE_LIMITED"
        elif isinstance(exc, Unavailable):
            status, code = 503, "SERVICE_UNAVAILABLE"
        else:
            from apps.checks.values import AnswerError, DefinitionError

            if isinstance(exc, AnswerError):
                status, code = 400, "INVALID_ANSWER"
            elif isinstance(exc, DefinitionError):
                status, code = 503, "SERVICE_UNAVAILABLE"
            else:
                return super().handle_exception(exc)
        return Response(
            {
                "code": code,
                "message": "Bitte erneut prüfen."
                if self.request.query_params.get("locale", "de") == "de"
                else "Please check again.",
                "request_id": getattr(self.request, "request_id", ""),
            },
            status=status,
            headers={"Retry-After": str(getattr(exc, "wait", 60))} if status == 429 else None,
        )

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


def read(request, cls):
    data = request.data
    serializer = cls(data=data)
    if not isinstance(data, dict) or set(data) - set(serializer.fields):
        raise ValidationError
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


PARAMS = [OpenApiParameter("locale", str, enum=["de", "en"])]
PAGES = PARAMS + [OpenApiParameter("limit", int), OpenApiParameter("cursor", str)]
MATCH = OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)
KEY = OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True)
ERRORS = {code: ErrorSerializer for code in (400, 401, 403, 404, 409, 429, 503)}


class PreferenceInput(serializers.Serializer):
    locale = serializers.ChoiceField(choices=["de", "en"])


class PreferenceDTO(PreferenceInput):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    is_staff = serializers.BooleanField()
    mfa_enabled = serializers.BooleanField()
    csrf_token = serializers.CharField()


class Preferences(PrivateView):
    def dto(self, request):
        preference, _ = Preference.objects.get_or_create(user=request.user)
        return Response(
            {
                "id": request.user.pk,
                "email": request.user.email,
                "is_staff": request.user.is_staff,
                "mfa_enabled": False,
                "locale": preference.locale,
                "csrf_token": get_token(request),
            }
        )

    @extend_schema(parameters=PARAMS, responses={200: PreferenceDTO, **ERRORS}, tags=["private"])
    def get(self, request):
        parameters(request, {"locale"})
        return self.dto(request)

    @extend_schema(
        parameters=PARAMS,
        request=PreferenceInput,
        responses={200: PreferenceDTO, **ERRORS},
        tags=["private"],
    )
    def patch(self, request):
        parameters(request, {"locale"})
        values = read(request, PreferenceInput)
        Preference.objects.update_or_create(user=request.user, defaults=values)
        return self.dto(request)


class WatchInput(serializers.Serializer):
    events = serializers.BooleanField(required=False)
    reminders = serializers.BooleanField(required=False)


class WatchDTO(serializers.Serializer):
    id = serializers.UUIDField()
    company = CompanyContextSerializer()
    events = serializers.BooleanField()
    reminders = serializers.BooleanField()
    consent_version = serializers.IntegerField()
    updated_at = serializers.DateTimeField()


class WatchPage(serializers.Serializer):
    results = WatchDTO(many=True)
    next = serializers.CharField(allow_null=True)


def watch_dto(row, locale):
    company = row.company
    return {
        "id": row.pk,
        "company": {
            "id": company.pk,
            "name": company.name,
            "paths": {
                "de": f"/de/unternehmen/{company.slug_de}/",
                "en": f"/en/companies/{company.slug_en}/",
            },
        },
        "events": row.events,
        "reminders": row.reminders,
        "consent_version": row.consent_version,
        "updated_at": row.updated_at,
    }


class Watches(PrivateView):
    @extend_schema(parameters=PAGES, responses={200: WatchPage, **ERRORS}, tags=["private"])
    def get(self, request):
        locale, _ = parameters(request, {"locale", "limit", "cursor"})
        return Response(
            page(
                Watch.objects.filter(user=request.user).select_related("company"),
                request,
                ["watches", str(request.user.pk)],
                ["created_at", "id"],
                lambda row: watch_dto(row, locale),
            )
        )


class WatchDetail(PrivateView):
    @extend_schema(
        parameters=PARAMS, request=WatchInput, responses={200: WatchDTO, **ERRORS}, tags=["private"]
    )
    @transaction.atomic
    def put(self, request, company_id):
        locale, _ = parameters(request, {"locale"})
        values = read(request, WatchInput)
        company = companies().filter(pk=company_id).first()
        if not company:
            raise NotFound
        row, _ = Watch.objects.get_or_create(user=request.user, company=company)
        row = Watch.objects.select_for_update().get(pk=row.pk)
        if any(getattr(row, key) != value for key, value in values.items()):
            for key, value in values.items():
                setattr(row, key, value)
            row.consent_version += 1
            row.save()
        from apps.notifications.service import cancel_ineligible

        cancel_ineligible(request.user.pk)
        from apps.privacy.service import record

        record(
            request.user.pk,
            "consent",
            row.pk,
            version=row.consent_version,
            choices={"events": row.events, "reminders": row.reminders},
        )
        return Response(watch_dto(row, locale))

    @extend_schema(
        parameters=PARAMS, request=None, responses={204: None, **ERRORS}, tags=["private"]
    )
    @transaction.atomic
    def delete(self, request, company_id):
        parameters(request, {"locale"})
        from apps.privacy.service import record

        for row in Watch.objects.filter(user=request.user, company_id=company_id):
            record(request.user.pk, "watch", row.pk)
            row.delete()
        from apps.notifications.service import cancel_ineligible

        cancel_ineligible(request.user.pk)
        return Response(status=204)


class SavedInput(serializers.Serializer):
    flow = serializers.ChoiceField(choices=["case", "discovery"])
    case_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    definition_version = serializers.RegexField(r"^(?:[a-f0-9]{64}|[a-f0-9-]{36})$")
    mode = serializers.ChoiceField(choices=["check", "estimate"])
    answers = serializers.DictField(child=serializers.JSONField(allow_null=True))


class SavedMeta(serializers.Serializer):
    id = serializers.UUIDField()
    flow = serializers.ChoiceField(choices=["case", "discovery"])
    case_id = serializers.UUIDField(allow_null=True)
    definition_version = serializers.CharField()
    record_version = serializers.IntegerField()
    payload_version = serializers.IntegerField()
    status = serializers.ChoiceField(choices=["draft", "completed"])
    title = serializers.CharField()
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class SavedDTO(SavedMeta):
    historical = serializers.DictField(child=serializers.JSONField(allow_null=True))
    current = serializers.DictField(child=serializers.JSONField(allow_null=True))
    mode = serializers.ChoiceField(choices=["check", "estimate"])
    answers = serializers.DictField(child=serializers.JSONField(allow_null=True))


class SavedPage(serializers.Serializer):
    results = SavedMeta(many=True)
    next = serializers.CharField(allow_null=True)


def saved_response(row, locale, *, status=200, limit=20, cursor=None):
    return Response(
        detail(row, locale, limit, cursor),
        status=status,
        headers={"ETag": f'"{row.record_version}"'},
    )


class SavedChecks(PrivateView):
    @extend_schema(
        operation_id="saved_checks_list",
        parameters=PAGES,
        responses={200: SavedPage, **ERRORS},
        tags=["private"],
    )
    def get(self, request):
        locale, _ = parameters(request, {"locale", "limit", "cursor"})
        query = SavedCheck.objects.filter(owner=request.user)
        return Response(
            page(
                query,
                request,
                ["saved", str(request.user.pk)],
                ["-updated_at", "id"],
                lambda row: metadata(row, locale),
            )
        )

    @extend_schema(
        parameters=PARAMS + [KEY],
        request=SavedInput,
        responses={200: SavedDTO, 201: SavedDTO, **ERRORS},
        tags=["private"],
    )
    def post(self, request):
        locale, _ = parameters(request, {"locale"})
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as error:
            raise ValidationError from error
        row, created = create(request, read(request, SavedInput), key)
        return saved_response(row, locale, status=201 if created else 200)


class SavedDetail(PrivateView):
    @extend_schema(parameters=PAGES, responses={200: SavedDTO, **ERRORS}, tags=["private"])
    def get(self, request, pk):
        locale, limit = parameters(request, {"locale", "limit", "cursor"})
        return saved_response(
            owned(request.user, pk), locale, limit=limit, cursor=request.query_params.get("cursor")
        )

    @extend_schema(
        parameters=PARAMS + [MATCH],
        request=SavedInput,
        responses={200: SavedDTO, **ERRORS},
        tags=["private"],
    )
    def patch(self, request, pk):
        locale, _ = parameters(request, {"locale"})
        row = update(request, pk, read(request, SavedInput))
        return saved_response(row, locale)

    @extend_schema(
        parameters=PARAMS + [MATCH], request=None, responses={204: None, **ERRORS}, tags=["private"]
    )
    def delete(self, request, pk):
        parameters(request, {"locale"})
        delete(request, pk)
        return Response(status=204)


class RecheckInput(serializers.Serializer):
    definition_version = serializers.CharField(required=False, max_length=64)


class RecheckDTO(serializers.Serializer):
    definition_version = serializers.CharField()
    record_version = serializers.IntegerField()
    flow = serializers.ChoiceField(choices=["case", "discovery"])
    case_id = serializers.UUIDField(allow_null=True)
    answers = serializers.DictField(child=serializers.JSONField(allow_null=True))
    proposals = serializers.ListField(
        child=serializers.DictField(child=serializers.JSONField(allow_null=True))
    )
    paths = serializers.DictField(child=serializers.CharField())


class SavedRecheck(PrivateView):
    @extend_schema(
        parameters=PARAMS + [MATCH],
        request=RecheckInput,
        responses={200: RecheckDTO, **ERRORS},
        tags=["private"],
    )
    def post(self, request, pk):
        locale, _ = parameters(request, {"locale"})
        row = owned(request.user, pk)
        if token_version(request) != row.record_version:
            raise Conflict
        return Response(
            recheck(request, row, locale, read(request, RecheckInput).get("definition_version"))
        )
