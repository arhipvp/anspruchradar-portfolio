from django.contrib import admin

from apps.cases.admin import HistoryAdmin

from .models import Erasure, Outbox


@admin.register(Erasure)
class ErasureAdmin(HistoryAdmin):
    list_display = ["requested_at", "state", "attempts", "failure_code"]
    list_filter = ["state", "failure_code"]


@admin.register(Outbox)
class OutboxAdmin(HistoryAdmin):
    list_display = ["occurred_at", "name", "scenario", "state", "failure_code"]
    list_filter = ["state", "failure_code", "scenario"]
