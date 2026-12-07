import unicodedata

from django.db import migrations


def populate_normalized_names(apps, schema_editor):
    for name in ("Company", "Product"):
        model = apps.get_model("catalogue", name)
        for row in model.objects.only("id", "name").iterator():
            normalized = " ".join(unicodedata.normalize("NFKC", row.name).casefold().split())
            model.objects.filter(pk=row.pk).update(normalized_name=normalized)


FORWARD = """
CREATE FUNCTION anspruchradar_public_company() RETURNS trigger AS $$
BEGIN
    IF OLD.editorial_saved_at IS NOT NULL AND (
        NEW.slug_de IS DISTINCT FROM OLD.slug_de OR
        NEW.slug_en IS DISTINCT FROM OLD.slug_en OR
        NEW.editorial_saved_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Public company addresses and visibility are permanent'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER public_company BEFORE UPDATE ON catalogue_company
FOR EACH ROW EXECUTE FUNCTION anspruchradar_public_company();
"""
REVERSE = """
DROP TRIGGER public_company ON catalogue_company;
DROP FUNCTION anspruchradar_public_company();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalogue", "0003_company_editorial_saved_at_company_normalized_name_and_more")
    ]
    operations = [
        # Existing companies stay private until explicitly saved by an editor.
        migrations.RunPython(populate_normalized_names, migrations.RunPython.noop),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
