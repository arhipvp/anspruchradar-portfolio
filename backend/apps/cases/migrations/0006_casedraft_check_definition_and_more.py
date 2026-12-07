from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0005_public_case_addresses"),
    ]

    operations = [
        migrations.AddField(
            model_name="casedraft",
            name="check_definition",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="caserevision",
            name="check_definition",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
