from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalogue", "0002_alter_legalentity_country_code"),
    ]

    operations = [
        migrations.AddField(
            model_name="company",
            name="editorial_saved_at",
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name="company",
            name="normalized_name",
            field=models.CharField(db_index=True, default="", editable=False, max_length=200),
        ),
        migrations.AddField(
            model_name="product",
            name="normalized_name",
            field=models.CharField(db_index=True, default="", editable=False, max_length=200),
        ),
    ]
