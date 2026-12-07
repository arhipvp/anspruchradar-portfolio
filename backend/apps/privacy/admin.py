from django.contrib import admin
from django.utils import timezone

from apps.cases.admin import HistoryAdmin

from .models import Closure, PrivacyEvent


@admin.register(Closure)
class ClosureAdmin(HistoryAdmin):
    list_display = ["owner_id", "state", "requested_at", "due_at", "overdue", "failure_code"]
    list_filter = ["state", "failure_code"]

    @admin.display(boolean=True)
    def overdue(self, obj):
        return obj.state != "complete" and obj.due_at <= timezone.now()


@admin.register(PrivacyEvent)
class PrivacyEventAdmin(HistoryAdmin):
    list_display = ["id", "kind", "created_at"]
    list_filter = ["kind"]
