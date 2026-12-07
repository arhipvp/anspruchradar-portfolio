from django.conf import settings
from django.db import DatabaseError, transaction
from django.http import JsonResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.accounts.api import ERRORS, PARAMS, BrowserSession, read
from apps.catalogue.public_api import parameters
from apps.checks.api import CheckView
from apps.checks.limits import rate_limit
from apps.checks.saved_service import Conflict

from . import service


class GuestCsrf(SessionAuthentication):
    def authenticate(self, request):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            self.enforce_csrf(request)
        return None


class ConsentDTO(serializers.Serializer):
    notice_version = serializers.CharField()
    enabled = serializers.BooleanField()
    allowed = serializers.BooleanField()
    revision = serializers.IntegerField()
    context = serializers.CharField()
    grant = serializers.UUIDField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True)
    withdrawal_pending = serializers.BooleanField()
    erasure_pending = serializers.BooleanField()
    csrf_token = serializers.CharField(allow_blank=True)


class ExplicitBoolean(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid")
        return data


class ChoiceInput(serializers.Serializer):
    notice_version = serializers.CharField(max_length=64, required=False, default="")
    allowed = ExplicitBoolean()
    adult = ExplicitBoolean(required=False, default=False)
    revision = serializers.IntegerField(min_value=0)
    context = serializers.CharField(max_length=44)


class EventInput(serializers.Serializer):
    event_id = serializers.UUIDField()
    flow_id = serializers.UUIDField()
    name = serializers.ChoiceField(choices=service.NAMES)
    scenario = serializers.ChoiceField(choices=service.SCENARIOS)
    locale = serializers.ChoiceField(choices=["de", "en"])
    grant = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=1)
    context = serializers.CharField(max_length=44)


class AcceptedDTO(serializers.Serializer):
    accepted = serializers.BooleanField()


class MeasurementView(CheckView):
    authentication_classes = [BrowserSession, GuestCsrf]

    def dispatch(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                response = super().dispatch(request, *args, **kwargs)
                if response.status_code >= 500:
                    transaction.set_rollback(True)
                return response
        except (DatabaseError, OSError):
            response = JsonResponse(
                {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Please check again.",
                    "request_id": getattr(request, "request_id", ""),
                },
                status=503,
            )
            response["Cache-Control"] = "private, no-store"
            response["Referrer-Policy"] = "no-referrer"
            return response

    def handle_exception(self, exc):
        if isinstance(exc, Conflict):
            return Response(
                {
                    "code": str(exc.get_codes()),
                    "message": "Reload the current choice.",
                    "request_id": getattr(self.request, "request_id", ""),
                },
                status=409,
            )
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


class AnalyticsConsent(MeasurementView):
    http_method_names = ["get", "put", "options"]

    @extend_schema(
        auth=[],
        parameters=[*PARAMS, OpenApiParameter("csrf", str, enum=["0"])],
        responses={200: ConsentDTO, **ERRORS},
        tags=["measurement"],
    )
    def get(self, request):
        parameters(request, {"locale", "csrf"})
        quiet = request.query_params.get("csrf") == "0"
        if "csrf" in request.query_params and not quiet:
            raise serializers.ValidationError({"csrf": "Only 0 is supported."})
        csrf_update = request.META.get("CSRF_COOKIE_NEEDS_UPDATE", False)
        try:
            value = service.read_consent(request)
        finally:
            if quiet:
                # A background read may finish after login rotates the CSRF
                # secret. It must never overwrite the browser's newer cookie.
                request.META["CSRF_COOKIE_NEEDS_UPDATE"] = csrf_update
        if quiet:
            value["csrf_token"] = ""
        response = Response(value)
        if value["context"] == "browser" and service.COOKIE in request.COOKIES:
            grant = service.browser_grant(request)
            if grant is None or grant.revoked_at is not None:
                response.delete_cookie(service.COOKIE, samesite="Lax")
        return response

    @extend_schema(
        auth=[],
        parameters=PARAMS,
        request=ChoiceInput,
        responses={200: ConsentDTO, **ERRORS},
        tags=["measurement"],
    )
    def put(self, request):
        parameters(request, {"locale"})
        values = read(request, ChoiceInput)
        if values["allowed"]:
            if not settings.ENABLE_MEASUREMENT:
                raise NotFound
            rate_limit(request, "all", namespace="analytics-consent", maximum=20)
        value = service.choose(request, values)
        response = Response(value)
        service.cookie(response, value)
        return response


class AnalyticsEvents(MeasurementView):
    http_method_names = ["post", "options"]

    def initial(self, request, *args, **kwargs):
        if not settings.ENABLE_MEASUREMENT:
            raise NotFound
        super().initial(request, *args, **kwargs)

    @extend_schema(
        auth=[],
        parameters=PARAMS,
        request=EventInput,
        responses={202: AcceptedDTO, **ERRORS},
        tags=["measurement"],
    )
    def post(self, request):
        parameters(request, {"locale"})
        values = read(request, EventInput)
        rate_limit(request, "all", namespace="analytics-events")
        return Response({"accepted": service.enqueue(request, values)}, status=202)
