from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html

from apps.checks.limits import Unavailable

from .crypto import decrypt
from .models import Signal
from .service import redact


@admin.register(Signal)
class SignalAdmin(admin.ModelAdmin):
    actions = ["remove_submitted_content"]
    list_display = ["id", "locale", "state", "created_at", "closed_at"]
    list_filter = ["state", "locale"]
    fields = ["id", "created_at", "locale", "content", "state", "closed_at"]
    readonly_fields = ["id", "created_at", "locale", "content", "closed_at"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Submitted content (untrusted; never fetched)")
    def content(self, obj):
        if not obj.ciphertext:
            return "Submitted content was removed. Only a minimal receipt remains."
        try:
            value = decrypt(obj.ciphertext)
        except Unavailable:
            return "Content unavailable: restore the signal keyring."
        return format_html(
            '<p><a href="{}" rel="noreferrer noopener" target="_blank">{}</a></p>'
            '<pre style="white-space:pre-wrap">{}</pre>',
            value["url"],
            value["url"],
            value["description"],
        )

    def save_model(self, request, obj, form, change):
        if not obj.ciphertext:
            obj.state = "closed"
        if obj.state == "closed" and not obj.closed_at:
            obj.closed_at = timezone.now()
        elif obj.state != "closed":
            obj.closed_at = None
        super().save_model(request, obj, form, change)

    @admin.action(
        description="Remove unsolicited private or sensitive content", permissions=["change"]
    )
    def remove_submitted_content(self, request, queryset):
        count = 0
        for obj in queryset:
            if redact(obj.pk, request.user):
                self.log_change(
                    request, obj, "Submitted content removed; restore instruction recorded."
                )
                count += 1
        self.message_user(request, f"Removed submitted content from {count} signal(s).")
