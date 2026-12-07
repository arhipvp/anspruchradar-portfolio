from django.db import transaction
from django.middleware.csrf import get_token
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.accounts.api import ERRORS, PAGES, PARAMS, PrivateView, read
from apps.catalogue.public_api import CompanyContextSerializer, page, parameters
from apps.checks.api import CheckView
from apps.checks.limits import rate_limit

from .models import Delivery, EventWithdrawal, Notification
from .service import public_case, remove
from .unsubscribe import use_token


class NoticeSource(serializers.Serializer):
    url = serializers.URLField()
    publisher = serializers.CharField()


class NoticeDeadline(serializers.Serializer):
    date = serializers.DateField(allow_null=True)
    instant = serializers.DateTimeField(allow_null=True)
    precision = serializers.CharField()
    timezone = serializers.CharField()
    action = serializers.CharField()
    point = serializers.CharField()


class NotificationDTO(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    summary = serializers.CharField()
    companies = CompanyContextSerializer(many=True)
    kind = serializers.CharField()
    confirmed_date = serializers.DateField()
    created_at = serializers.DateTimeField()
    read = serializers.BooleanField()
    email_state = serializers.CharField()
    possible_duplicate = serializers.BooleanField()
    withdrawn = serializers.BooleanField()
    case_available = serializers.BooleanField()
    stale = serializers.BooleanField()
    changed = serializers.BooleanField()
    paths = serializers.DictField(child=serializers.CharField())
    sources = NoticeSource(many=True)
    deadlines = NoticeDeadline(many=True)


class NotificationPage(serializers.Serializer):
    results = NotificationDTO(many=True)
    next = serializers.CharField(allow_null=True)


class ReadInput(serializers.Serializer):
    read = serializers.BooleanField()


def dto(row, locale):
    revision = row.case.current_revision
    delivery = Delivery.objects.filter(notification=row).first()
    return {
        "id": row.pk,
        **row.content[locale],
        "companies": [
            {
                "id": company["id"],
                "name": company["name"],
                "paths": {
                    lang: "/"
                    + lang
                    + ("/unternehmen/" if lang == "de" else "/companies/")
                    + company["slug_" + lang]
                    + "/"
                    for lang in ("de", "en")
                },
            }
            for company in row.content.get("companies", [])
        ],
        "kind": row.kind,
        "confirmed_date": row.content["confirmed_date"],
        "created_at": row.created_at,
        "read": bool(row.read_at),
        "email_state": delivery.state if delivery else "not_requested",
        "possible_duplicate": bool(delivery and delivery.uncertain_retries),
        "withdrawn": bool(
            row.case.withdrawn_at
            or row.event_id
            and EventWithdrawal.objects.filter(event_id=row.event_id).exists()
        ),
        "case_available": public_case(row.case),
        "stale": not revision
        or not revision.review_due_at
        or revision.review_due_at <= timezone.now(),
        "changed": bool(row.event_id and row.event.revision_id != row.case.current_revision_id)
        or row.reminderpoint_set.exclude(
            deadline__action__revision_id=row.case.current_revision_id
        ).exists(),
        "paths": {
            lang: "/"
            + lang
            + ("/faelle/" if lang == "de" else "/cases/")
            + getattr(row.case, "slug_" + lang)
            + "/"
            + (f"#event-{row.event_id}" if row.event_id else "")
            for lang in ("de", "en")
        },
        "sources": row.content.get("sources", []),
        "deadlines": [
            {
                "date": p.deadline.date,
                "instant": p.deadline.instant,
                "precision": p.deadline.precision,
                "timezone": p.deadline.timezone,
                "action": getattr(p.deadline.action, "label_" + locale),
                "point": p.point,
            }
            for p in row.reminderpoint_set.select_related("deadline__action")
        ],
    }


class Notifications(PrivateView):
    @extend_schema(parameters=PAGES, responses={200: NotificationPage, **ERRORS}, tags=["private"])
    def get(self, request):
        locale, _ = parameters(request, {"locale", "limit", "cursor"})
        return Response(
            page(
                Notification.objects.filter(
                    owner=request.user, deleted_at__isnull=True
                ).select_related("case__current_revision"),
                request,
                ["notifications", str(request.user.pk)],
                ["-created_at", "id"],
                lambda row: dto(row, locale),
            )
        )


class NotificationDetail(PrivateView):
    def owned(self, request, pk):
        row = (
            Notification.objects.filter(owner=request.user, pk=pk, deleted_at__isnull=True)
            .select_related("case__current_revision")
            .first()
        )
        if not row:
            raise NotFound
        return row

    @extend_schema(
        parameters=PARAMS,
        request=ReadInput,
        responses={200: NotificationDTO, **ERRORS},
        tags=["private"],
    )
    @transaction.atomic
    def patch(self, request, pk):
        locale, _ = parameters(request, {"locale"})
        row = self.owned(request, pk)
        row = Notification.objects.select_for_update().get(pk=row.pk)
        if row.deleted_at:
            raise NotFound
        row.read_at = timezone.now() if read(request, ReadInput)["read"] else None
        row.save(update_fields=["read_at"])
        return Response(dto(row, locale))

    @extend_schema(
        parameters=PARAMS, request=None, responses={204: None, **ERRORS}, tags=["private"]
    )
    def delete(self, request, pk):
        parameters(request, {"locale"})
        remove(self.owned(request, pk))
        return Response(status=204)


class UnsubscribeInput(serializers.Serializer):
    token = serializers.CharField(max_length=8192, trim_whitespace=False)
    confirm = serializers.BooleanField(default=False)


class UnsubscribeTarget(serializers.Serializer):
    company = serializers.CharField()
    events = serializers.BooleanField()
    reminders = serializers.BooleanField()


class UnsubscribeDTO(serializers.Serializer):
    confirmed = serializers.BooleanField()
    targets = UnsubscribeTarget(many=True)


class CsrfDTO(serializers.Serializer):
    csrf_token = serializers.CharField()


class EmailUnsubscribe(CheckView):
    @extend_schema(auth=[], parameters=PARAMS, responses={200: CsrfDTO, **ERRORS}, tags=["email"])
    def get(self, request):
        parameters(request, {"locale"})
        return Response({"csrf_token": get_token(request)})

    @extend_schema(
        parameters=PARAMS,
        request=UnsubscribeInput,
        auth=[],
        responses={200: UnsubscribeDTO, **ERRORS},
        tags=["email"],
    )
    def post(self, request):
        locale, _ = parameters(request, {"locale"})
        rate_limit(request, "all", namespace="unsubscribe")
        values = read(request, UnsubscribeInput)
        return Response(use_token(values["token"], values["confirm"], locale))
