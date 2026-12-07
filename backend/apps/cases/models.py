import copy
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Historical records cannot be updated; create a new revision")

    def delete(self):
        raise ValidationError("Historical records cannot be deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValidationError("Historical records cannot be updated; create a new revision")

    def bulk_create(self, objs, **kwargs):
        if kwargs.get("update_conflicts"):
            raise ValidationError("Historical records cannot be overwritten")
        return super().bulk_create(objs, **kwargs)


class ImmutableRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Historical records cannot be updated; create a new revision")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Historical records cannot be deleted")


class ProcessStatus(models.TextChoices):
    UNKNOWN = "unknown", "Unknown"
    ONGOING = "ongoing", "Ongoing"
    DECIDED = "decided", "Decision published"
    CLOSED = "closed", "Closed"


class Confirmation(models.TextChoices):
    UNVERIFIED = "unverified", "Unverified"
    CONFIRMED = "confirmed", "Confirmed"
    CONFLICT = "conflict", "Conflicting sources"


class CaseKind(models.TextChoices):
    INFORMATION = "information", "Information only"
    INTERACTIVE = "interactive", "Interactive check"


class BilingualContent(models.Model):
    indexing_approved = models.BooleanField(default=False)
    title_de = models.CharField(max_length=240)
    title_en = models.CharField(max_length=240)
    summary_de = models.TextField()
    summary_en = models.TextField()
    conditions_de = models.TextField(blank=True)
    conditions_en = models.TextField(blank=True)
    limitations_de = models.TextField(blank=True)
    limitations_en = models.TextField(blank=True)
    next_step_de = models.TextField(blank=True)
    next_step_en = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=CaseKind, default=CaseKind.INFORMATION)
    process_status = models.CharField(
        max_length=20, choices=ProcessStatus, default=ProcessStatus.UNKNOWN
    )
    confirmation = models.CharField(
        max_length=20, choices=Confirmation, default=Confirmation.UNVERIFIED
    )

    class Meta:
        abstract = True


class Case(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug_de = models.SlugField(unique=True)
    slug_en = models.SlugField(unique=True)
    companies = models.ManyToManyField("catalogue.Company", related_name="cases")
    legal_entities = models.ManyToManyField("catalogue.LegalEntity", blank=True)
    products = models.ManyToManyField("catalogue.Product", blank=True)
    current_revision = models.ForeignKey(
        "CaseRevision", on_delete=models.PROTECT, null=True, blank=True, related_name="current_for"
    )
    withdrawn_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        permissions = [("publish_case", "Confirm publication, events and withdrawal")]

    def __str__(self):
        return self.slug_de

    def save(self, *args, **kwargs):
        self.clean()
        return super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        previous = type(self).objects.filter(pk=self.pk).first() if not self._state.adding else None
        if (
            previous
            and Publication.objects.filter(revision__case_id=self.pk).exists()
            and (self.slug_de != previous.slug_de or self.slug_en != previous.slug_en)
        ):
            raise ValidationError("Published case addresses are permanent.")
        if self.current_revision_id and self.current_revision.case_id != self.pk:
            raise ValidationError({"current_revision": "Revision must belong to this case"})


class CaseDraft(BilingualContent):
    case = models.OneToOneField(
        Case, primary_key=True, on_delete=models.CASCADE, related_name="draft"
    )
    updated_at = models.DateTimeField(auto_now=True)
    sources = models.JSONField(default=list, blank=True)
    actions = models.JSONField(default=list, blank=True)
    check_definition = models.JSONField(default=dict, blank=True)
    discovery_profile = models.JSONField(default=dict, blank=True)
    review_due_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Draft {self.case_id}"

    def save(self, *args, **kwargs):
        # Assign before preview/fingerprint, and retain on subsequent reviews.
        if isinstance(self.actions, list):
            self.actions = copy.deepcopy(self.actions)
            for action in self.actions:
                if not isinstance(action, dict):
                    continue
                action.setdefault("identity", str(uuid.uuid4()))
                deadlines = action.get("deadlines", [])
                for deadline in deadlines if isinstance(deadlines, list) else []:
                    if isinstance(deadline, dict):
                        deadline.setdefault("identity", str(uuid.uuid4()))
            if kwargs.get("update_fields"):
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"actions"}
        return super().save(*args, **kwargs)


class CaseRevision(BilingualContent, ImmutableRecord):
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="revisions")
    number = models.PositiveIntegerField()
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_due_at = models.DateTimeField(null=True, blank=True)
    catalogue_snapshot = models.JSONField(default=dict, blank=True)
    check_definition = models.JSONField(default=dict, blank=True)
    discovery_profile = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["case", "number"], name="case_revision_number"),
            models.CheckConstraint(condition=models.Q(number__gte=1), name="revision_positive"),
            models.CheckConstraint(
                condition=(
                    models.Q(reviewed_at__isnull=True, reviewed_by__isnull=True)
                    | models.Q(reviewed_at__isnull=False, reviewed_by__isnull=False)
                ),
                name="reviewer_and_date_together",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(review_due_at__isnull=True)
                    | models.Q(reviewed_at__isnull=False, review_due_at__gt=models.F("reviewed_at"))
                ),
                name="review_due_after_review",
            ),
        ]

    def __str__(self):
        return f"{self.case_id} v{self.number}"


class SourceReference(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="sources")
    url = models.URLField(max_length=2000)
    publisher = models.CharField(max_length=200)

    def __str__(self):
        return self.publisher


class SourceSnapshot(ImmutableRecord):
    class Access(models.TextChoices):
        UNCHECKED = "unchecked", "Not checked"
        READ = "read", "Read"
        RESTRICTED = "restricted", "Restricted"
        UNAVAILABLE = "unavailable", "Unavailable"
        CONFLICT = "conflict", "Conflicting"

    revision = models.ForeignKey(CaseRevision, on_delete=models.PROTECT, related_name="sources")
    source = models.ForeignKey(SourceReference, on_delete=models.PROTECT)
    url = models.URLField(max_length=2000)
    publisher = models.CharField(max_length=200, blank=True)
    event_date = models.DateField(null=True, blank=True)
    page_date = models.DateField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    access = models.CharField(max_length=20, choices=Access, default=Access.UNCHECKED)
    evidence_note = models.TextField(blank=True, max_length=4000)

    def __str__(self):
        return str(self.pk)

    def clean(self):
        super().clean()
        if self.source.case_id != self.revision.case_id:
            raise ValidationError("Source must belong to the revision's case")


class CaseEvent(ImmutableRecord):
    revision = models.ForeignKey(CaseRevision, on_delete=models.PROTECT, related_name="events")
    title_de = models.CharField(max_length=240)
    title_en = models.CharField(max_length=240)
    summary_de = models.TextField()
    summary_en = models.TextField()
    event_date = models.DateField()
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField()
    confirmation_key = models.UUIDField(unique=True, null=True, blank=True, editable=False)

    def __str__(self):
        return str(self.pk)


class CaseAction(ImmutableRecord):
    class Availability(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        OPEN = "open", "Available"
        CLOSED = "closed", "Closed"

    revision = models.ForeignKey(CaseRevision, on_delete=models.PROTECT, related_name="actions")
    identity = models.UUIDField(null=True, blank=True)
    label_de = models.CharField(max_length=200)
    label_en = models.CharField(max_length=200)
    official_url = models.URLField(max_length=2000, blank=True)
    availability = models.CharField(
        max_length=20, choices=Availability, default=Availability.UNKNOWN
    )

    def __str__(self):
        return str(self.pk)


class ActionDeadline(ImmutableRecord):
    class Precision(models.TextChoices):
        DATE = "date", "Date only"
        INSTANT = "instant", "Exact instant"

    action = models.ForeignKey(CaseAction, on_delete=models.PROTECT, related_name="deadlines")
    identity = models.UUIDField(null=True, blank=True)
    source = models.ForeignKey(SourceSnapshot, on_delete=models.PROTECT)
    precision = models.CharField(max_length=10, choices=Precision)
    date = models.DateField(null=True, blank=True)
    instant = models.DateTimeField(null=True, blank=True)
    timezone = models.CharField(max_length=64, default="Europe/Berlin")
    confirmation = models.CharField(
        max_length=20, choices=Confirmation, default=Confirmation.UNVERIFIED
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(precision="date", date__isnull=False, instant__isnull=True)
                    | models.Q(precision="instant", date__isnull=True, instant__isnull=False)
                ),
                name="deadline_precision_matches_value",
            )
        ]

    def __str__(self):
        return str(self.pk)

    def clean(self):
        super().clean()
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValidationError({"timezone": "Use a valid IANA time zone"}) from error
        if self.source.revision_id != self.action.revision_id:
            raise ValidationError("Deadline evidence must belong to the action's revision")


class Publication(ImmutableRecord):
    revision = models.OneToOneField(CaseRevision, on_delete=models.PROTECT)
    fingerprint = models.CharField(max_length=64)
    reason = models.TextField(max_length=2000)

    def __str__(self):
        return str(self.revision)


class EditorialLog(ImmutableRecord):
    class Kind(models.TextChoices):
        PUBLISH = "publish", "Publish"
        EVENT = "event", "Confirm event"
        WITHDRAW = "withdraw", "Withdraw"

    case = models.ForeignKey(Case, on_delete=models.PROTECT, related_name="editorial_logs")
    revision = models.ForeignKey(CaseRevision, on_delete=models.PROTECT, null=True, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=20, choices=Kind)
    reason = models.TextField(max_length=2000)
    event = models.OneToOneField(CaseEvent, on_delete=models.PROTECT, null=True, blank=True)

    def __str__(self):
        return f"{self.case_id}: {self.kind}"
