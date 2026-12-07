import uuid

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("catalogue", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Case",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("slug_de", models.SlugField(unique=True)),
                ("slug_en", models.SlugField(unique=True)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
                ("companies", models.ManyToManyField(related_name="cases", to="catalogue.company")),
                ("legal_entities", models.ManyToManyField(blank=True, to="catalogue.legalentity")),
                ("products", models.ManyToManyField(blank=True, to="catalogue.product")),
            ],
        ),
        migrations.CreateModel(
            name="CaseDraft",
            fields=[
                ("title_de", models.CharField(max_length=240)),
                ("title_en", models.CharField(max_length=240)),
                ("summary_de", models.TextField()),
                ("summary_en", models.TextField()),
                ("conditions_de", models.TextField(blank=True)),
                ("conditions_en", models.TextField(blank=True)),
                ("limitations_de", models.TextField(blank=True)),
                ("limitations_en", models.TextField(blank=True)),
                ("next_step_de", models.TextField(blank=True)),
                ("next_step_en", models.TextField(blank=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("information", "Information only"),
                            ("interactive", "Interactive check"),
                        ],
                        default="information",
                        max_length=20,
                    ),
                ),
                (
                    "process_status",
                    models.CharField(
                        choices=[
                            ("unknown", "Unknown"),
                            ("ongoing", "Ongoing"),
                            ("decided", "Decision published"),
                            ("closed", "Closed"),
                        ],
                        default="unknown",
                        max_length=20,
                    ),
                ),
                (
                    "confirmation",
                    models.CharField(
                        choices=[
                            ("unverified", "Unverified"),
                            ("confirmed", "Confirmed"),
                            ("conflict", "Conflicting sources"),
                        ],
                        default="unverified",
                        max_length=20,
                    ),
                ),
                (
                    "case",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        primary_key=True,
                        related_name="draft",
                        serialize=False,
                        to="cases.case",
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="CaseRevision",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                ("title_de", models.CharField(max_length=240)),
                ("title_en", models.CharField(max_length=240)),
                ("summary_de", models.TextField()),
                ("summary_en", models.TextField()),
                ("conditions_de", models.TextField(blank=True)),
                ("conditions_en", models.TextField(blank=True)),
                ("limitations_de", models.TextField(blank=True)),
                ("limitations_en", models.TextField(blank=True)),
                ("next_step_de", models.TextField(blank=True)),
                ("next_step_en", models.TextField(blank=True)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("information", "Information only"),
                            ("interactive", "Interactive check"),
                        ],
                        default="information",
                        max_length=20,
                    ),
                ),
                (
                    "process_status",
                    models.CharField(
                        choices=[
                            ("unknown", "Unknown"),
                            ("ongoing", "Ongoing"),
                            ("decided", "Decision published"),
                            ("closed", "Closed"),
                        ],
                        default="unknown",
                        max_length=20,
                    ),
                ),
                (
                    "confirmation",
                    models.CharField(
                        choices=[
                            ("unverified", "Unverified"),
                            ("confirmed", "Confirmed"),
                            ("conflict", "Conflicting sources"),
                        ],
                        default="unverified",
                        max_length=20,
                    ),
                ),
                ("number", models.PositiveIntegerField()),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_due_at", models.DateTimeField(blank=True, null=True)),
                (
                    "case",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="revisions",
                        to="cases.case",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="CaseEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                ("title_de", models.CharField(max_length=240)),
                ("title_en", models.CharField(max_length=240)),
                ("summary_de", models.TextField()),
                ("summary_en", models.TextField()),
                ("event_date", models.DateField()),
                ("confirmed_at", models.DateTimeField()),
                (
                    "confirmed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "revision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="events",
                        to="cases.caserevision",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="CaseAction",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                ("label_de", models.CharField(max_length=200)),
                ("label_en", models.CharField(max_length=200)),
                ("official_url", models.URLField(blank=True, max_length=2000)),
                (
                    "availability",
                    models.CharField(
                        choices=[
                            ("unknown", "Unknown"),
                            ("open", "Available"),
                            ("closed", "Closed"),
                        ],
                        default="unknown",
                        max_length=20,
                    ),
                ),
                (
                    "revision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="actions",
                        to="cases.caserevision",
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.AddField(
            model_name="case",
            name="current_revision",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="current_for",
                to="cases.caserevision",
            ),
        ),
        migrations.CreateModel(
            name="SourceReference",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("url", models.URLField(max_length=2000)),
                ("publisher", models.CharField(max_length=200)),
                (
                    "case",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sources",
                        to="cases.case",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="SourceSnapshot",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                ("url", models.URLField(max_length=2000)),
                ("event_date", models.DateField(blank=True, null=True)),
                ("page_date", models.DateField(blank=True, null=True)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                (
                    "access",
                    models.CharField(
                        choices=[
                            ("unchecked", "Not checked"),
                            ("read", "Read"),
                            ("restricted", "Restricted"),
                            ("unavailable", "Unavailable"),
                            ("conflict", "Conflicting"),
                        ],
                        default="unchecked",
                        max_length=20,
                    ),
                ),
                ("evidence_note", models.TextField(blank=True, max_length=4000)),
                (
                    "revision",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="sources",
                        to="cases.caserevision",
                    ),
                ),
                (
                    "source",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="cases.sourcereference"
                    ),
                ),
            ],
            options={
                "abstract": False,
            },
        ),
        migrations.CreateModel(
            name="ActionDeadline",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(default=django.utils.timezone.now, editable=False),
                ),
                (
                    "precision",
                    models.CharField(
                        choices=[("date", "Date only"), ("instant", "Exact instant")], max_length=10
                    ),
                ),
                ("date", models.DateField(blank=True, null=True)),
                ("instant", models.DateTimeField(blank=True, null=True)),
                ("timezone", models.CharField(default="Europe/Berlin", max_length=64)),
                (
                    "confirmation",
                    models.CharField(
                        choices=[
                            ("unverified", "Unverified"),
                            ("confirmed", "Confirmed"),
                            ("conflict", "Conflicting sources"),
                        ],
                        default="unverified",
                        max_length=20,
                    ),
                ),
                (
                    "action",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="deadlines",
                        to="cases.caseaction",
                    ),
                ),
                (
                    "source",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="cases.sourcesnapshot"
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="caserevision",
            constraint=models.UniqueConstraint(
                fields=("case", "number"), name="case_revision_number"
            ),
        ),
        migrations.AddConstraint(
            model_name="caserevision",
            constraint=models.CheckConstraint(
                condition=models.Q(("number__gte", 1)), name="revision_positive"
            ),
        ),
        migrations.AddConstraint(
            model_name="caserevision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("reviewed_at__isnull", True), ("reviewed_by__isnull", True)),
                    models.Q(("reviewed_at__isnull", False), ("reviewed_by__isnull", False)),
                    _connector="OR",
                ),
                name="reviewer_and_date_together",
            ),
        ),
        migrations.AddConstraint(
            model_name="caserevision",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("review_due_at__isnull", True),
                    models.Q(
                        ("review_due_at__gt", models.F("reviewed_at")),
                        ("reviewed_at__isnull", False),
                    ),
                    _connector="OR",
                ),
                name="review_due_after_review",
            ),
        ),
        migrations.AddConstraint(
            model_name="actiondeadline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("date__isnull", False), ("instant__isnull", True), ("precision", "date")
                    ),
                    models.Q(
                        ("date__isnull", True), ("instant__isnull", False), ("precision", "instant")
                    ),
                    _connector="OR",
                ),
                name="deadline_precision_matches_value",
            ),
        ),
    ]
