from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("checks", "0001_initial"),
        ("cases", "0007_casedraft_discovery_profile_and_more"),
    ]
    operations = [
        migrations.RunSQL(
            """
        CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON checks_discoveryrevision
        FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();
        CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON checks_discoverypublication
        FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();
        CREATE FUNCTION anspruchradar_discovery_pointer() RETURNS trigger AS $$
        BEGIN
            IF NEW.current_revision_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM checks_discoverypublication
                WHERE revision_id = NEW.current_revision_id
            ) THEN
                RAISE EXCEPTION 'Discovery requires a publication seal' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        CREATE TRIGGER discovery_pointer BEFORE INSERT OR UPDATE ON checks_discoverydraft
        FOR EACH ROW EXECUTE FUNCTION anspruchradar_discovery_pointer();
        """,
            """
        DROP TRIGGER discovery_pointer ON checks_discoverydraft;
        DROP FUNCTION anspruchradar_discovery_pointer();
        DROP TRIGGER immutable_history ON checks_discoverypublication;
        DROP TRIGGER immutable_history ON checks_discoveryrevision;
        """,
        )
    ]
