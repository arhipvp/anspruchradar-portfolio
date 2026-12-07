from django.db import DatabaseError, connection
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ok", "unavailable"])


class LiveView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: HealthSerializer}, auth=[], tags=["operations"])
    def get(self, request):
        return Response({"status": "ok"}, headers={"Cache-Control": "no-store"})


class ReadyView(LiveView):
    @extend_schema(
        responses={200: HealthSerializer, 503: HealthSerializer}, auth=[], tags=["operations"]
    )
    def get(self, request):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                ready = cursor.fetchone() == (1,)
        except DatabaseError:
            ready = False
        return Response(
            {"status": "ok" if ready else "unavailable"},
            status=200 if ready else 503,
            headers={"Cache-Control": "no-store"},
        )


class OperationsView(LiveView):
    @extend_schema(
        responses={200: HealthSerializer, 503: HealthSerializer}, auth=[], tags=["operations"]
    )
    def get(self, request):
        from .operations import healthy

        try:
            ready = healthy()
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                ready = ready and cursor.fetchone() == (1,)
        except DatabaseError:
            ready = False
        return Response(
            {"status": "ok" if ready else "unavailable"},
            status=200 if ready else 503,
            headers={"Cache-Control": "no-store"},
        )
