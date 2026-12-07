from django.db import migrations

TABLES = (
    "cases_caserevision",
    "cases_sourcesnapshot",
    "cases_caseevent",
    "cases_caseaction",
    "cases_actiondeadline",
)

FORWARD = """
CREATE FUNCTION anspruchradar_immutable_history() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Historical records are immutable; create a new revision'
        USING ERRCODE = '23514';
END;
$$ LANGUAGE plpgsql;
""" + "\n".join(
    f"CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE ON {table} "
    "FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();"
    for table in TABLES
)
REVERSE = "\n".join(f"DROP TRIGGER immutable_history ON {table};" for table in TABLES)
REVERSE += "\nDROP FUNCTION anspruchradar_immutable_history();"


class Migration(migrations.Migration):
    dependencies = [("cases", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
