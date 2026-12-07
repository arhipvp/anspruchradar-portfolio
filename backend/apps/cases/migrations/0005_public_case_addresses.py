from django.db import migrations

FORWARD = """
CREATE FUNCTION anspruchradar_public_case() RETURNS trigger AS $$
BEGIN
    IF (NEW.slug_de IS DISTINCT FROM OLD.slug_de OR NEW.slug_en IS DISTINCT FROM OLD.slug_en)
       AND EXISTS (
           SELECT 1 FROM cases_publication p
           JOIN cases_caserevision r ON r.id = p.revision_id WHERE r.case_id = OLD.id
       ) THEN
        RAISE EXCEPTION 'Published case addresses are permanent' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER public_case BEFORE UPDATE ON cases_case
FOR EACH ROW EXECUTE FUNCTION anspruchradar_public_case();

CREATE OR REPLACE FUNCTION anspruchradar_seal_publication() RETURNS trigger AS $$
BEGIN
    -- Same root lock order as the editorial publication service.
    PERFORM c.id FROM cases_case c JOIN cases_caserevision r ON r.case_id = c.id
        WHERE r.id = NEW.revision_id FOR UPDATE OF c;
    PERFORM id FROM cases_caserevision WHERE id = NEW.revision_id FOR UPDATE;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""
REVERSE = """
DROP TRIGGER public_case ON cases_case;
DROP FUNCTION anspruchradar_public_case();
CREATE OR REPLACE FUNCTION anspruchradar_seal_publication() RETURNS trigger AS $$
BEGIN
    PERFORM id FROM cases_caserevision WHERE id = NEW.revision_id FOR UPDATE;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("cases", "0004_seal_publications"),
        ("catalogue", "0004_public_company_guards"),
    ]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
