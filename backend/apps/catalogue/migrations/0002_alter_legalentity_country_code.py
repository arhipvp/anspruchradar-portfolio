from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalogue", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="legalentity",
            name="country_code",
            field=models.CharField(blank=True, default="", max_length=2),
        ),
    ]
