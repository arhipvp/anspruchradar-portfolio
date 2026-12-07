import difflib
import json

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from apps.cases.admin import HistoryAdmin

from .discovery_editorial import definition_fingerprint, publish_discovery, validate_global
from .models import DiscoveryDraft, DiscoveryPublication, DiscoveryRevision
from .values import DefinitionError


class DiscoveryPublishForm(forms.Form):
    expected_fingerprint = forms.CharField(max_length=64, widget=forms.HiddenInput)
    reason = forms.CharField(max_length=2000, widget=forms.Textarea(attrs={"rows": 3}))
    confirm = forms.BooleanField(
        label="I checked both translations, paths and linked case profiles"
    )


@admin.register(DiscoveryDraft)
class DiscoveryAdmin(admin.ModelAdmin):
    readonly_fields = ["current_revision", "updated_at", "review_link"]

    def has_add_permission(self, request):
        return not DiscoveryDraft.objects.exists() and super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            if change:
                locked = DiscoveryDraft.objects.select_for_update().get(pk=obj.pk)
                obj.current_revision_id = locked.current_revision_id
            super().save_model(request, obj, form, change)

    @admin.display(description="Review")
    def review_link(self, obj):
        return format_html(
            '<a href="{}">Preview discovery DE/EN and publication diff</a>',
            reverse("admin:checks_discovery_review", args=[obj.pk]),
        )

    def get_urls(self):
        return [
            path(
                "<int:object_id>/review/",
                self.admin_site.admin_view(self.review),
                name="checks_discovery_review",
            )
        ] + super().get_urls()

    def review(self, request, object_id):
        draft = get_object_or_404(DiscoveryDraft, pk=object_id)
        if not self.has_view_permission(request, draft):
            raise PermissionDenied
        can_publish = self.has_change_permission(request, draft) and request.user.has_perm(
            "checks.publish_discovery"
        )
        token = definition_fingerprint(draft.definition)
        form = DiscoveryPublishForm(
            request.POST if request.method == "POST" else None,
            initial={"expected_fingerprint": token},
        )
        if request.method == "POST":
            if not can_publish:
                raise PermissionDenied
            if form.is_valid():
                values = dict(form.cleaned_data)
                values.pop("confirm")
                try:
                    publish_discovery(actor=request.user, **values)
                except ValidationError as error:
                    form.add_error(None, error)
                else:
                    self.message_user(request, "Discovery publication confirmed.", messages.SUCCESS)
                    return HttpResponseRedirect(request.path)
        errors = []
        try:
            validate_global(draft.definition)
        except DefinitionError as error:
            errors.append(str(error))
        definition = draft.definition if isinstance(draft.definition, dict) else {}
        raw = definition.get("nodes", [])

        def pretty(value):
            return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)

        previous = draft.current_revision.definition if draft.current_revision_id else {}
        return TemplateResponse(
            request,
            "admin/checks/discovery_review.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "original": draft,
                "title": "Discovery · DE/EN review",
                "definition": definition,
                "nodes": [node for node in raw if isinstance(node, dict)]
                if isinstance(raw, list)
                else [],
                "structure": pretty(draft.definition),
                "errors": errors,
                "form": form,
                "can_publish": can_publish,
                "history": DiscoveryPublication.objects.select_related(
                    "actor", "revision"
                ).order_by("-created_at"),
                "diff": "\n".join(
                    difflib.unified_diff(
                        pretty(previous).splitlines(),
                        pretty(draft.definition).splitlines(),
                        fromfile="published",
                        tofile="draft",
                        lineterm="",
                    )
                ),
            },
            status=400 if request.method == "POST" else 200,
        )


admin.site.register(DiscoveryRevision, HistoryAdmin)
admin.site.register(DiscoveryPublication, HistoryAdmin)
