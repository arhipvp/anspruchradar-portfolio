"""Read-only guest API. Explicit DTOs never serialize editorial models wholesale."""

from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError as ModelValidationError
from django.db import DatabaseError
from django.db.models import Case as SQLCase
from django.db.models import DateTimeField, F, IntegerField, Min, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, Greatest
from django.http import Http404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.cases.models import Case, CaseEvent

from .models import Company, normalize_alias


class PathsSerializer(serializers.Serializer):
    de = serializers.CharField()
    en = serializers.CharField()


class ErrorSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    request_id = serializers.CharField()


class ProductSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    legal_entity = serializers.CharField(allow_null=True)


class CompanySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    paths = PathsSerializer()
    description = serializers.CharField()
    aliases = serializers.ListField(child=serializers.CharField())
    products = ProductSerializer(many=True)
    indexing_allowed = serializers.BooleanField()
    updated_at = serializers.DateTimeField()


class CompanyPageSerializer(serializers.Serializer):
    results = CompanySerializer(many=True)
    next = serializers.CharField(allow_null=True)


class DeadlineSerializer(serializers.Serializer):
    precision = serializers.ChoiceField(choices=["date", "instant"])
    date = serializers.DateField(allow_null=True)
    instant = serializers.DateTimeField(allow_null=True)
    timezone = serializers.CharField()
    state = serializers.ChoiceField(choices=["future", "today", "expired", "unconfirmed"])


class ActionSerializer(serializers.Serializer):
    label = serializers.CharField()
    availability = serializers.ChoiceField(choices=["open", "closed", "unknown"])
    state = serializers.ChoiceField(
        choices=["open", "closed", "unknown", "stale", "today", "expired"]
    )
    official_url = serializers.URLField(allow_null=True)
    deadlines = DeadlineSerializer(many=True)


class ContextSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class CompanyContextSerializer(ContextSerializer):
    paths = PathsSerializer()


class CasePreviewSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    summary = serializers.CharField()
    paths = PathsSerializer()
    kind = serializers.ChoiceField(choices=["information", "interactive"])
    check_available = serializers.BooleanField()
    process_status = serializers.CharField()
    confirmation = serializers.CharField()
    source_freshness = serializers.ChoiceField(choices=["fresh", "stale", "unknown"])
    reviewed_at = serializers.DateTimeField(allow_null=True)
    review_due_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField()
    indexing_allowed = serializers.BooleanField()
    companies = CompanyContextSerializer(many=True)
    actions = ActionSerializer(many=True)


class CasePageSerializer(serializers.Serializer):
    results = CasePreviewSerializer(many=True)
    next = serializers.CharField(allow_null=True)


class SourceSerializer(serializers.Serializer):
    url = serializers.URLField()
    publisher = serializers.CharField()
    access = serializers.CharField()
    read_at = serializers.DateTimeField(allow_null=True)
    page_date = serializers.DateField(allow_null=True)
    event_date = serializers.DateField(allow_null=True)


class EventSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    title = serializers.CharField()
    summary = serializers.CharField()
    event_date = serializers.DateField()
    confirmed_at = serializers.DateTimeField()
    revision_number = serializers.IntegerField()
    withdrawn = serializers.BooleanField()


class EventPageSerializer(serializers.Serializer):
    results = EventSerializer(many=True)
    next = serializers.CharField(allow_null=True)


class CaseDetailSerializer(CasePreviewSerializer):
    conditions = serializers.CharField()
    limitations = serializers.CharField()
    next_step = serializers.CharField()
    products = ContextSerializer(many=True)
    legal_entities = ContextSerializer(many=True)
    sources = SourceSerializer(many=True)
    events = EventPageSerializer()


PARAMETERS = [
    OpenApiParameter("locale", str, enum=["de", "en"], description="Defaults to de."),
    OpenApiParameter("limit", int, description="1–50; default 20."),
    OpenApiParameter("cursor", str, description="Opaque next cursor, bound to query and locale."),
]
ERRORS = {400: ErrorSerializer, 404: ErrorSerializer, 503: ErrorSerializer}


def parameters(request, allowed):
    if set(request.query_params) - allowed or any(
        len(request.query_params.getlist(key)) != 1 for key in request.query_params
    ):
        raise ValidationError
    locale = request.query_params.get("locale", "de")
    if locale not in {"de", "en"}:
        raise ValidationError
    try:
        limit = int(request.query_params.get("limit", "20"))
    except ValueError as error:
        raise ValidationError from error
    if not 1 <= limit <= 50 or len(request.query_params.get("cursor", "")) > 4096:
        raise ValidationError
    return locale, limit


def page(queryset, request, scope, ordering, serialize):
    locale, limit = parameters(request, set(request.query_params) | {"locale", "limit", "cursor"})
    context = [scope, locale, limit]
    cursor = request.query_params.get("cursor")
    if cursor:
        try:
            payload = signing.loads(cursor, salt="catalogue-v1", max_age=3600)
            values = payload["position"]
            if payload["context"] != context or len(values) != len(ordering):
                raise ValueError
            condition = Q(pk__in=[])
            equal = Q()
            for field, value in zip(ordering, values, strict=True):
                name = field.lstrip("-")
                condition |= equal & Q(
                    **{name + ("__lt" if field.startswith("-") else "__gt"): value}
                )
                equal &= Q(**{name: value})
            queryset = queryset.filter(condition)
        except (
            signing.BadSignature,
            KeyError,
            ValueError,
            TypeError,
            ModelValidationError,
        ) as error:
            raise ValidationError from error
    rows = list(queryset.order_by(*ordering)[: limit + 1])
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        values = [getattr(last, name.lstrip("-")) for name in ordering]
        values = [
            value.isoformat()
            if isinstance(value, (date, datetime))
            else str(value)
            if isinstance(value, UUID)
            else value
            for value in values
        ]
        next_cursor = signing.dumps({"context": context, "position": values}, salt="catalogue-v1")
    return {"results": [serialize(row) for row in rows[:limit]], "next": next_cursor}


def companies():
    return Company.objects.filter(editorial_saved_at__isnull=False).prefetch_related(
        "aliases", "products__legal_entity"
    )


def events(case_id):
    return CaseEvent.objects.filter(
        revision__case_id=case_id,
        revision__publication__isnull=False,
        editoriallog__kind="event",
        editoriallog__case_id=F("revision__case_id"),
        editoriallog__revision_id=F("revision_id"),
    ).select_related("revision")


def cases():
    latest = events(OuterRef("pk")).order_by("-confirmed_at").values("confirmed_at")[:1]
    withdrawals = (
        events(OuterRef("pk"))
        .filter(eventwithdrawal__isnull=False)
        .order_by("-eventwithdrawal__created_at")
        .values("eventwithdrawal__created_at")[:1]
    )
    return (
        Case.objects.filter(
            current_revision__publication__isnull=False,
            withdrawn_at__isnull=True,
            current_revision__case_id=F("pk"),
        )
        .select_related("current_revision", "current_revision__publication")
        .annotate(
            public_updated_at=Greatest(
                F("current_revision__publication__created_at"),
                Coalesce(
                    Subquery(latest, output_field=DateTimeField()),
                    F("current_revision__publication__created_at"),
                ),
                Coalesce(
                    Subquery(withdrawals, output_field=DateTimeField()),
                    F("current_revision__publication__created_at"),
                ),
            )
        )
        .prefetch_related("current_revision__actions__deadlines", "current_revision__sources")
    )


def company_dto(company, locale):
    from .seo import company_eligible, company_modified

    return {
        "id": company.pk,
        "name": company.name,
        "indexing_allowed": bool(settings.PUBLIC_INDEXING_ENABLED and company_eligible(company)),
        "updated_at": company_modified(company),
        "paths": {
            "de": f"/de/unternehmen/{company.slug_de}/",
            "en": f"/en/companies/{company.slug_en}/",
        },
        "description": getattr(company, "description_" + locale),
        "aliases": sorted(alias.name for alias in company.aliases.all()),
        "products": [
            {
                "id": product.pk,
                "name": product.name,
                "legal_entity": product.legal_entity.name if product.legal_entity else None,
            }
            for product in sorted(company.products.all(), key=lambda item: (item.name, item.pk))
        ],
    }


def freshness(revision, now):
    if not revision.reviewed_at or not revision.review_due_at:
        return "unknown"
    return "stale" if revision.review_due_at <= now else "fresh"


def action_dto(action, locale, fresh, now):
    deadlines = []
    for deadline in sorted(action.deadlines.all(), key=lambda item: str(item.pk)):
        today = now.astimezone(ZoneInfo(deadline.timezone)).date()
        state = "unconfirmed"
        if deadline.confirmation == "confirmed":
            if deadline.precision == "instant":
                state = "expired" if deadline.instant <= now else "future"
            else:
                state = (
                    "expired"
                    if deadline.date < today
                    else "today"
                    if deadline.date == today
                    else "future"
                )
        deadlines.append(
            {
                "precision": deadline.precision,
                "date": deadline.date,
                "instant": deadline.instant,
                "timezone": deadline.timezone,
                "state": state,
            }
        )
    state = action.availability
    if state == "open":
        states = {item["state"] for item in deadlines}
        state = (
            "expired"
            if "expired" in states
            else "unknown"
            if "unconfirmed" in states
            else "today"
            if "today" in states
            else "open"
        )
        if fresh != "fresh":
            state = "stale"
    return {
        "label": getattr(action, "label_" + locale),
        "availability": action.availability,
        "state": state,
        "official_url": action.official_url if state == "open" else None,
        "deadlines": deadlines,
    }


def case_dto(case, locale):
    revision = case.current_revision
    now = timezone.now()
    fresh = freshness(revision, now)
    return {
        "id": case.pk,
        "title": getattr(revision, "title_" + locale),
        "summary": getattr(revision, "summary_" + locale),
        "paths": {"de": f"/de/faelle/{case.slug_de}/", "en": f"/en/cases/{case.slug_en}/"},
        "kind": revision.kind,
        "check_available": revision.kind == "interactive" and bool(revision.check_definition),
        "process_status": revision.process_status,
        "confirmation": revision.confirmation,
        "source_freshness": fresh,
        "reviewed_at": revision.reviewed_at,
        "review_due_at": revision.review_due_at,
        "updated_at": case.public_updated_at,
        "indexing_allowed": bool(settings.PUBLIC_INDEXING_ENABLED and revision.indexing_approved),
        "companies": [
            {
                "id": item["id"],
                "name": item["name"],
                "paths": {
                    "de": f"/de/unternehmen/{item['slug_de']}/",
                    "en": f"/en/companies/{item['slug_en']}/",
                },
            }
            for item in revision.catalogue_snapshot.get("companies", [])
        ],
        "actions": [
            action_dto(action, locale, fresh, now)
            for action in sorted(revision.actions.all(), key=lambda item: str(item.pk))
        ],
    }


class PublicView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def handle_exception(self, exc):
        if isinstance(exc, DatabaseError):
            status, code = 503, "SERVICE_UNAVAILABLE"
        elif isinstance(exc, (NotFound, Http404, Company.DoesNotExist, Case.DoesNotExist)):
            status, code = 404, "NOT_FOUND"
        elif isinstance(exc, (ValidationError, ModelValidationError, ValueError)):
            status, code = 400, "INVALID_REQUEST"
        else:
            return super().handle_exception(exc)
        locale = self.request.query_params.get("locale", "de")
        messages = {
            "de": {
                400: "Bitte prüfen Sie die Anfrage.",
                404: "Dieser Eintrag ist nicht verfügbar.",
                503: "Der Dienst ist vorübergehend nicht erreichbar.",
            },
            "en": {
                400: "Please check the request.",
                404: "This entry is unavailable.",
                503: "The service is temporarily unavailable.",
            },
        }
        return Response(
            {
                "code": code,
                "message": messages.get(locale, messages["de"])[status],
                "request_id": getattr(self.request, "request_id", ""),
            },
            status=status,
        )


class CompanyList(PublicView):
    @extend_schema(
        operation_id="companies_list",
        parameters=PARAMETERS + [OpenApiParameter("q", str, description="At most 200 characters.")],
        responses={200: CompanyPageSerializer, **ERRORS},
        tags=["catalogue"],
    )
    def get(self, request):
        locale, _ = parameters(request, {"locale", "q", "limit", "cursor"})
        raw = request.query_params.get("q", "")
        if len(raw) > 200:
            raise ValidationError
        query = normalize_alias(raw)
        rows = companies()
        if query:
            fields = ["normalized_name", "aliases__normalized_name", "products__normalized_name"]
            conditions = Q(pk__in=[])
            ranks = []
            rank = 0
            for lookup in ("exact", "startswith", "contains"):
                for field in fields:
                    condition = Q(**{field + "__" + lookup: query})
                    conditions |= condition
                    ranks.append(When(condition, then=Value(rank)))
                    rank += 1
            rows = rows.filter(conditions).annotate(
                rank=Min(SQLCase(*ranks, default=Value(9), output_field=IntegerField()))
            )
        else:
            rows = rows.annotate(rank=Value(0, output_field=IntegerField()))
        return Response(
            page(
                rows,
                request,
                "companies:" + query,
                ["rank", "normalized_name", "id"],
                lambda row: company_dto(row, locale),
            )
        )


class CompanyDetail(PublicView):
    @extend_schema(
        parameters=PARAMETERS[:1], responses={200: CompanySerializer, **ERRORS}, tags=["catalogue"]
    )
    def get(self, request, id=None, slug=None):
        locale, _ = parameters(request, {"locale"})
        key = {"pk": id} if id else {"slug_" + locale: slug}
        return Response(company_dto(companies().get(**key), locale))


class CaseList(PublicView):
    @extend_schema(
        operation_id="cases_list",
        parameters=PARAMETERS + [OpenApiParameter("company_id", UUID)],
        responses={200: CasePageSerializer, **ERRORS},
        tags=["cases"],
    )
    def get(self, request):
        locale, _ = parameters(request, {"locale", "limit", "cursor", "company_id"})
        rows = cases()
        company = request.query_params.get("company_id")
        if company is not None:
            company = str(UUID(company))
            if not companies().filter(pk=company).exists():
                raise NotFound
            rows = rows.filter(
                current_revision__catalogue_snapshot__companies__contains=[{"id": company}]
            )
        return Response(
            page(
                rows,
                request,
                "cases:" + str(company),
                ["-public_updated_at", "id"],
                lambda row: case_dto(row, locale),
            )
        )


class CaseDetail(PublicView):
    @extend_schema(
        parameters=PARAMETERS, responses={200: CaseDetailSerializer, **ERRORS}, tags=["cases"]
    )
    def get(self, request, id=None, slug=None):
        locale, _ = parameters(request, {"locale", "limit", "cursor"})
        key = {"pk": id} if id else {"slug_" + locale: slug}
        case = cases().get(**key)
        revision = case.current_revision
        result = case_dto(case, locale)
        result.update(
            {
                name: getattr(revision, name + "_" + locale)
                for name in ("conditions", "limitations", "next_step")
            }
        )
        result.update(
            {
                name: [
                    {"id": item["id"], "name": item["name"]}
                    for item in revision.catalogue_snapshot.get(name, [])
                ]
                for name in ("products", "legal_entities")
            }
        )
        result["sources"] = [
            {
                name: getattr(source, name)
                for name in ("url", "publisher", "access", "read_at", "page_date", "event_date")
            }
            for source in sorted(revision.sources.all(), key=lambda item: str(item.pk))
        ]

        def event_dto(event):
            return {
                "id": event.pk,
                "title": getattr(event, "title_" + locale),
                "summary": getattr(event, "summary_" + locale),
                "event_date": event.event_date,
                "confirmed_at": event.confirmed_at,
                "revision_number": event.revision.number,
                "withdrawn": hasattr(event, "eventwithdrawal"),
            }

        result["events"] = page(
            events(case.pk),
            request,
            "events:" + str(case.pk),
            ["-event_date", "-confirmed_at", "id"],
            event_dto,
        )
        return Response(result)
