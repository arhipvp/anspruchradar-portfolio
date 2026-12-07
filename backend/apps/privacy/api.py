from uuid import UUID

from allauth.account.internal.flows.reauthentication import did_recently_reauthenticate
from django.contrib.auth import logout
from django.http import FileResponse
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.accounts.api import ERRORS, KEY, PARAMS, PrivateView, read
from apps.catalogue.public_api import parameters
from apps.checks.limits import Unavailable, rate_limit
from apps.checks.saved_service import Conflict

from .service import close, export_file


def recent(request):
    if not did_recently_reauthenticate(request._request):
        raise Conflict(code="REAUTHENTICATION_REQUIRED")


class EmptyInput(serializers.Serializer):
    pass


class CloseInput(serializers.Serializer):
    confirm = serializers.BooleanField()
    expected_owner_id = serializers.UUIDField()

    def validate_confirm(self, value):
        if not value:
            raise serializers.ValidationError("Explicit confirmation required.")
        return value


class ClosureDTO(serializers.Serializer):
    access_revoked = serializers.BooleanField()
    cleanup = serializers.CharField()
    due_at = serializers.DateTimeField()


class AccountExport(PrivateView):
    @extend_schema(
        parameters=PARAMS,
        request=EmptyInput,
        responses={200: OpenApiTypes.BINARY, **ERRORS},
        tags=["private"],
    )
    def post(self, request):
        parameters(request, {"locale"})
        read(request, EmptyInput)
        recent(request)
        rate_limit(request, request.user.pk, namespace="export", maximum=2, seconds=3600)
        try:
            output = export_file(request.user)
        except OSError as error:
            raise Unavailable from error
        try:
            response = FileResponse(
                output,
                as_attachment=True,
                filename="anspruchradar-data.json",
                content_type="application/json; charset=utf-8",
            )
        except BaseException:
            output.close()
            raise
        response["Cache-Control"] = "private, no-store"
        response["Referrer-Policy"] = "no-referrer"
        return response


class AccountClose(PrivateView):
    @extend_schema(
        parameters=PARAMS + [KEY],
        request=CloseInput,
        responses={202: ClosureDTO, **ERRORS},
        tags=["private"],
    )
    def post(self, request):
        parameters(request, {"locale"})
        values = read(request, CloseInput)
        if values["expected_owner_id"] != request.user.pk:
            raise Conflict(code="ACCOUNT_CHANGED")
        recent(request)
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as error:
            raise serializers.ValidationError from error
        job = close(request.user.pk, key)
        from apps.measurement.service import AGE, COOKIE, DENIED_COOKIE, revoke_browser

        revoke_browser(request)
        logout(request._request)
        response = Response(
            {"access_revoked": True, "cleanup": job.state, "due_at": job.due_at}, status=202
        )
        response.delete_cookie(COOKIE, samesite="Lax")
        from django.conf import settings

        response.set_cookie(
            DENIED_COOKIE, "1", max_age=AGE, secure=settings.SESSION_COOKIE_SECURE, samesite="Lax"
        )
        return response
