from django import forms
from django.contrib import admin

from apps.cases.admin import HistoryAdmin
from apps.cases.editorial import require_editor

from .models import EventWithdrawal, ReminderPoint
from .service import withdraw_event


class WithdrawalForm(forms.ModelForm):
    confirm = forms.BooleanField(
        label="I confirm withdrawing this event; queued emails will be cancelled"
    )

    class Meta:
        model = EventWithdrawal
        fields = ["event", "reason"]


@admin.register(EventWithdrawal)
class EventWithdrawalAdmin(HistoryAdmin):
    form = WithdrawalForm
    list_display = ["event", "created_at"]
    readonly_fields = ["actor", "created_at"]

    def has_add_permission(self, request):
        return request.user.is_staff and request.user.has_perm("cases.publish_case")

    def save_model(self, request, obj, form, change):
        require_editor(request.user)
        record = withdraw_event(obj.event, request.user, obj.reason)
        obj.pk = record.pk


@admin.register(ReminderPoint)
class ReminderPointAdmin(HistoryAdmin):
    list_display = ["case", "point", "due_at", "state"]
    list_filter = ["state", "point"]
