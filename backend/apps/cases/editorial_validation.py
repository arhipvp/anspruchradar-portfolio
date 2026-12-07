"""Bounded draft structures; no source downloads or executable editorial input."""

from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from .models import ActionDeadline, CaseAction, Confirmation, SourceSnapshot


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Expected an object.")
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError("Unknown fields: " + ", ".join(sorted(unknown)))
        return super().to_internal_value(data)


class PublicURLField(serializers.URLField):
    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password:
            raise serializers.ValidationError("Use an HTTP(S) URL without credentials.")
        return value


class SourceInput(StrictSerializer):
    publisher = serializers.CharField(max_length=200)
    url = PublicURLField(max_length=2000)
    access = serializers.ChoiceField(choices=SourceSnapshot.Access)
    read_at = serializers.DateTimeField(required=False, allow_null=True)
    page_date = serializers.DateField(required=False, allow_null=True)
    event_date = serializers.DateField(required=False, allow_null=True)
    evidence_note = serializers.CharField(max_length=4000)


class DeadlineInput(StrictSerializer):
    identity = serializers.UUIDField(required=False)
    source_index = serializers.IntegerField(min_value=0, max_value=19)
    precision = serializers.ChoiceField(choices=ActionDeadline.Precision)
    date = serializers.DateField(required=False, allow_null=True)
    instant = serializers.DateTimeField(required=False, allow_null=True)
    timezone = serializers.CharField(max_length=64, default="Europe/Berlin")
    confirmation = serializers.ChoiceField(choices=Confirmation)

    def validate(self, data):
        if (data["precision"] == "date" and (not data.get("date") or data.get("instant"))) or (
            data["precision"] == "instant" and (not data.get("instant") or data.get("date"))
        ):
            raise serializers.ValidationError("Precision must match exactly one date or instant.")
        try:
            ZoneInfo(data["timezone"])
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise serializers.ValidationError("Invalid IANA timezone.") from error
        return data


class ActionInput(StrictSerializer):
    identity = serializers.UUIDField(required=False)
    label_de = serializers.CharField(max_length=200)
    label_en = serializers.CharField(max_length=200)
    official_url = PublicURLField(max_length=2000, required=False, allow_blank=True)
    availability = serializers.ChoiceField(choices=CaseAction.Availability)
    deadlines = DeadlineInput(many=True, max_length=10, required=False, default=list)


class DraftStructure(StrictSerializer):
    sources = SourceInput(many=True, min_length=1, max_length=20)
    actions = ActionInput(many=True, max_length=20)

    def validate(self, data):
        actions = [str(a["identity"]) for a in data["actions"] if a.get("identity")]
        deadlines = [
            str(d["identity"]) for a in data["actions"] for d in a["deadlines"] if d.get("identity")
        ]
        if len(actions) != len(set(actions)) or len(deadlines) != len(set(deadlines)):
            raise serializers.ValidationError(
                "Action/deadline identities must be unique within a case."
            )
        return data
