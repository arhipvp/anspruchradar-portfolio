import difflib
import json
import uuid

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from rest_framework.exceptions import ValidationError as InputValidationError

from .editorial import (
    CONTENT_FIELDS,
    confirm_event,
    draft_payload,
    fingerprint,
    publish_case,
    require_editor,
    validate_publication,
    withdraw_case,
)
from .editorial_validation import PublicURLField
from .models import (
    ActionDeadline,
    Case,
    CaseAction,
    CaseDraft,
    CaseEvent,
    CaseRevision,
    EditorialLog,
    Publication,
    SourceReference,
    SourceSnapshot,
)

admin.site.site_header = "AnspruchRadar · Redaktion"
admin.site.site_title = "AnspruchRadar staff"
admin.site.index_title = "Editorial workspace"


class ConfirmationForm(forms.Form):
    reason = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))
    confirm = forms.BooleanField(label="I checked the evidence and both translations")


class PublishForm(ConfirmationForm):
    expected_fingerprint = forms.CharField(max_length=64, widget=forms.HiddenInput)


class EventForm(ConfirmationForm):
    revision_id = forms.UUIDField(widget=forms.HiddenInput)
    confirmation_key = forms.UUIDField(widget=forms.HiddenInput)
    title_de = forms.CharField(max_length=240)
    title_en = forms.CharField(max_length=240)
    summary_de = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))
    summary_en = forms.CharField(max_length=4000, widget=forms.Textarea(attrs={"rows": 3}))
    event_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))


class WithdrawForm(ConfirmationForm):
    revision_id = forms.UUIDField(widget=forms.HiddenInput)


@admin.register(Case)
class CaseAdmin(admin.ModelAdmin):
    list_display = ["slug_de", "slug_en", "current_revision", "withdrawn_at", "review_link"]
    search_fields = ["slug_de", "slug_en"]
    readonly_fields = ["id", "current_revision", "withdrawn_at", "review_link"]
    filter_horizontal = ["companies", "legal_entities", "products"]

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (
            ["slug_de", "slug_en"] if obj and obj.current_revision_id else []
        )

    def save_model(self, request, obj, form, change):
        if change:
            Case.objects.select_for_update().get(pk=obj.pk)
        super().save_model(request, obj, form, change)

    @admin.display(description="Review")
    def review_link(self, obj):
        if not obj.pk:
            return "Save the case first."
        return format_html(
            '<a href="{}">Preview DE/EN and publication history</a>', self.review_url(obj)
        )

    def review_url(self, obj):
        return reverse("admin:cases_case_review", args=[obj.pk])

    def get_urls(self):
        return [
            path(
                "<uuid:object_id>/review/",
                self.admin_site.admin_view(self.review),
                name="cases_case_review",
            ),
            path(
                "<uuid:object_id>/confirm/<str:operation>/",
                self.admin_site.admin_view(self.confirm),
                name="cases_case_confirm",
            ),
        ] + super().get_urls()

    def review(self, request, object_id):
        from django.utils import timezone

        case = get_object_or_404(Case, pk=object_id)
        if not self.has_view_permission(request, case):
            raise PermissionDenied
        draft = CaseDraft.objects.filter(case=case).first()
        payload = draft_payload(case, draft) if draft else None
        errors = []
        if draft:
            try:
                validate_publication(case, draft, timezone.now())
            except ValidationError as error:
                errors = error.messages
        previous = case.current_revision
        sources = []
        for source in draft.sources if draft and isinstance(draft.sources, list) else []:
            if not isinstance(source, dict):
                continue
            try:
                url = PublicURLField().run_validation(source.get("url"))
            except InputValidationError:
                url = None
            sources.append({**source, "safe_url": url})
        fields = (
            [
                {
                    "name": name,
                    "de": getattr(draft, name + "_de"),
                    "en": getattr(draft, name + "_en"),
                }
                for name in ("title", "summary", "conditions", "limitations", "next_step")
            ]
            if draft
            else []
        )
        differences = []
        if draft:
            for name in CONTENT_FIELDS:
                before = str(getattr(previous, name)) if previous else ""
                after = str(getattr(draft, name))
                differences.extend(
                    difflib.unified_diff(
                        before.splitlines(),
                        after.splitlines(),
                        fromfile=name + " published",
                        tofile=name + " draft",
                        lineterm="",
                    )
                )
            differences.extend(
                difflib.unified_diff(
                    json.dumps(
                        {
                            key: value
                            for key, value in previous.check_definition.items()
                            if key != "source_ids"
                        }
                        if previous
                        else {},
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    ).splitlines(),
                    json.dumps(
                        draft.check_definition, ensure_ascii=False, indent=2, sort_keys=True
                    ).splitlines(),
                    fromfile="check_definition published",
                    tofile="check_definition draft",
                    lineterm="",
                )
            )
        definition = (
            draft.check_definition if draft and isinstance(draft.check_definition, dict) else {}
        )
        if draft:
            before_profile = (
                {
                    key: value
                    for key, value in previous.discovery_profile.items()
                    if key not in {"source_ids", "question_specs"}
                }
                if previous
                else {}
            )
            differences.extend(
                difflib.unified_diff(
                    json.dumps(
                        before_profile, ensure_ascii=False, indent=2, sort_keys=True
                    ).splitlines(),
                    json.dumps(
                        draft.discovery_profile, ensure_ascii=False, indent=2, sort_keys=True
                    ).splitlines(),
                    fromfile="discovery_profile published",
                    tofile="discovery_profile draft",
                    lineterm="",
                )
            )
        check_nodes = definition.get("nodes", [])
        context = {
            **self.admin_site.each_context(request),
            "title": f"Review: {case}",
            "opts": self.model._meta,
            "original": case,
            "case": case,
            "draft": draft,
            "fields": fields,
            "validation_errors": errors,
            "sources": sources,
            "current_stale": bool(
                previous
                and (not previous.review_due_at or previous.review_due_at <= timezone.now())
            ),
            "diff": "\n".join(differences),
            "check_nodes": [node for node in check_nodes if isinstance(node, dict)]
            if isinstance(check_nodes, list)
            else [],
            "check_method": json.dumps(definition.get("estimate"), indent=2, ensure_ascii=False),
            "discovery_profile": json.dumps(
                draft.discovery_profile if draft else {}, ensure_ascii=False, indent=2
            ),
            "structure": json.dumps(payload, cls=DjangoJSONEncoder, indent=2, ensure_ascii=False),
            "sources_before": json.dumps(
                list(
                    previous.sources.values(
                        "url", "publisher", "access", "read_at", "evidence_note"
                    )
                )
                if previous
                else [],
                cls=DjangoJSONEncoder,
                indent=2,
                ensure_ascii=False,
            ),
            "actions_before": list(previous.actions.prefetch_related("deadlines"))
            if previous
            else [],
            "publish_form": PublishForm(
                prefix="publish", initial={"expected_fingerprint": fingerprint(payload)}
            )
            if draft
            else None,
            "event_form": EventForm(
                prefix="event",
                initial={"revision_id": case.current_revision_id, "confirmation_key": uuid.uuid4()},
            ),
            "withdraw_form": WithdrawForm(
                prefix="withdraw", initial={"revision_id": case.current_revision_id}
            ),
            "draft_url": reverse("admin:cases_casedraft_change", args=[case.pk])
            if draft
            else reverse("admin:cases_casedraft_add") + f"?case={case.pk}",
            "can_publish": self.has_change_permission(request, case)
            and request.user.has_perm("cases.publish_case"),
            "history": case.editorial_logs.select_related("actor", "revision").order_by(
                "-created_at"
            ),
        }
        return TemplateResponse(request, "admin/cases/review.html", context)

    def confirm(self, request, object_id, operation):
        case = get_object_or_404(Case, pk=object_id)
        require_editor(request.user)
        if not self.has_change_permission(request, case):
            raise PermissionDenied
        if request.method != "POST":
            return HttpResponseRedirect(self.review_url(case))
        forms_by_operation = {"publish": PublishForm, "event": EventForm, "withdraw": WithdrawForm}
        if operation not in forms_by_operation:
            from django.http import Http404

            raise Http404
        form = forms_by_operation[operation](request.POST, prefix=operation)
        if form.is_valid():
            values = dict(form.cleaned_data)
            values.pop("confirm")
            try:
                if operation == "publish":
                    publish_case(case_id=case.pk, actor=request.user, **values)
                elif operation == "event":
                    confirm_event(case_id=case.pk, actor=request.user, **values)
                else:
                    withdraw_case(case_id=case.pk, actor=request.user, **values)
            except ValidationError as error:
                form.add_error(None, error)
            else:
                self.message_user(
                    request,
                    "Confirmed. Eligible notifications are queued in the closed test environment.",
                    messages.SUCCESS,
                )
                return HttpResponseRedirect(self.review_url(case))
        return TemplateResponse(
            request,
            "admin/cases/confirmation.html",
            {
                **self.admin_site.each_context(request),
                "title": f"Confirm {operation}: {case}",
                "form": form,
                "review_url": self.review_url(case),
            },
            status=400,
        )


@admin.register(CaseDraft)
class CaseDraftAdmin(admin.ModelAdmin):
    list_display = ["case", "title_de", "title_en", "updated_at"]
    readonly_fields = ["updated_at"]
    save_on_top = True

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (["case"] if obj else [])

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            Case.objects.select_for_update().get(pk=obj.case_id)
            super().save_model(request, obj, form, change)


class HistoryAdmin(admin.ModelAdmin):
    actions = None

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


for model in (
    CaseRevision,
    SourceSnapshot,
    CaseEvent,
    CaseAction,
    ActionDeadline,
    Publication,
    EditorialLog,
):
    admin.site.register(model, HistoryAdmin)


@admin.register(SourceReference)
class SourceReferenceAdmin(admin.ModelAdmin):
    list_display = ["publisher", "url", "case"]
    search_fields = ["publisher", "url"]

    def get_readonly_fields(self, request, obj=None):
        return ["case"] if obj else []

    def has_delete_permission(self, request, obj=None):
        return False
