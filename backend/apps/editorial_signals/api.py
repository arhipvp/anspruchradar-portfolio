import json
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.middleware.csrf import get_token
from django.utils.crypto import salted_hmac
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.accounts.api import ERRORS, KEY, PARAMS, read
from apps.cases.editorial_validation import PublicURLField
from apps.catalogue.public_api import parameters
from apps.checks.api import CheckView
from apps.checks.limits import RateLimited, rate_limit
from apps.checks.saved_service import Conflict
from apps.notifications.api import CsrfDTO

from .crypto import encrypt
from .models import Signal


class SignalInput(serializers.Serializer):
    url = PublicURLField(max_length=2000)
    description = serializers.CharField(max_length=2000)


class SignalDTO(serializers.Serializer):
    accepted = serializers.BooleanField()


class EditorialSignals(CheckView):
    def initial(self, request, *args, **kwargs):
        if not settings.ENABLE_EDITORIAL_SIGNALS:
            raise NotFound
        return super().initial(request, *args, **kwargs)

    @extend_schema(auth=[], parameters=PARAMS, responses={200: CsrfDTO, **ERRORS}, tags=["signals"])
    def get(self, request):
        parameters(request, {"locale"})
        return Response({"csrf_token": get_token(request)})

    @extend_schema(
        auth=[],
        parameters=PARAMS + [KEY],
        request=SignalInput,
        responses={202: SignalDTO, **ERRORS},
        tags=["signals"],
    )
    @transaction.atomic
    def post(self, request):
        locale, _ = parameters(request, {"locale"})
        values = read(request, SignalInput)
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as error:
            raise ValidationError from error
        digest = salted_hmac(
            "editorial-signal-v1",
            json.dumps({**values, "locale": locale}, sort_keys=True),
            algorithm="sha256",
        ).hexdigest()
        rate_limit(request, "all", namespace="signals", maximum=5, seconds=600)
        old = Signal.objects.filter(request_key=key).first()
        if old:
            if old.fingerprint != digest:
                raise Conflict
            return Response({"accepted": True}, status=202)
        key_id, ciphertext = encrypt(values)
        row, created = Signal.objects.get_or_create(
            request_key=key,
            defaults={
                "fingerprint": digest,
                "key_id": key_id,
                "ciphertext": ciphertext,
                "locale": locale,
            },
        )
        if not created and row.fingerprint != digest:
            raise Conflict
        return Response({"accepted": True}, status=202)

    def handle_exception(self, exc):
        if isinstance(exc, Conflict):
            return Response(
                {
                    "code": "REVISION_CONFLICT",
                    "message": "Please check again.",
                    "request_id": getattr(self.request, "request_id", ""),
                },
                status=409,
            )
        response = super().handle_exception(exc)
        if isinstance(exc, RateLimited):
            response["Retry-After"] = "600"
        return response
