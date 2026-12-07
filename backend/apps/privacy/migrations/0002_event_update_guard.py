from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("privacy", "0001_initial"),
        ("cases", "0009_casedraft_indexing_approved_and_more"),
    ]
    operations = [
        migrations.RunSQL(
            "CREATE TRIGGER privacy_event_no_update BEFORE UPDATE ON privacy_privacyevent "
            "FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();",
            "DROP TRIGGER privacy_event_no_update ON privacy_privacyevent;",
        )
    ]
