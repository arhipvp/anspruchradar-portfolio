from django.db import migrations

FORWARD = """
CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON cases_publication
FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();
CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON cases_editoriallog
FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();

CREATE FUNCTION anspruchradar_sealed_revision() RETURNS trigger AS $$
DECLARE revision_uuid uuid;
BEGIN
    IF TG_TABLE_NAME = 'cases_actiondeadline' THEN
        SELECT revision_id INTO revision_uuid FROM cases_caseaction WHERE id = NEW.action_id;
    ELSE
        revision_uuid := NEW.revision_id;
    END IF;
    -- Serialize additions with sealing even under concurrent database connections.
    PERFORM id FROM cases_caserevision WHERE id = revision_uuid FOR UPDATE;
    IF EXISTS (SELECT 1 FROM cases_publication WHERE revision_id = revision_uuid) THEN
        RAISE EXCEPTION 'Published evidence and actions are sealed; create a new revision'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE FUNCTION anspruchradar_seal_publication() RETURNS trigger AS $$
BEGIN
    PERFORM id FROM cases_caserevision WHERE id = NEW.revision_id FOR UPDATE;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER seal_publication BEFORE INSERT ON cases_publication
FOR EACH ROW EXECUTE FUNCTION anspruchradar_seal_publication();
""" + "\n".join(
    f"CREATE TRIGGER sealed_revision BEFORE INSERT ON {table} "
    "FOR EACH ROW EXECUTE FUNCTION anspruchradar_sealed_revision();"
    for table in ("cases_sourcesnapshot", "cases_caseaction", "cases_actiondeadline")
)

REVERSE = """
DROP TRIGGER sealed_revision ON cases_sourcesnapshot;
DROP TRIGGER sealed_revision ON cases_caseaction;
DROP TRIGGER sealed_revision ON cases_actiondeadline;
DROP TRIGGER seal_publication ON cases_publication;
DROP FUNCTION anspruchradar_seal_publication();
DROP FUNCTION anspruchradar_sealed_revision();
DROP TRIGGER immutable_history ON cases_editoriallog;
DROP TRIGGER immutable_history ON cases_publication;
"""


class Migration(migrations.Migration):
    dependencies = [("cases", "0003_alter_case_options_casedraft_actions_and_more")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
