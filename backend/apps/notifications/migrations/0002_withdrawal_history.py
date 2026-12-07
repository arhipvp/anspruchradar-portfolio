from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("notifications", "0001_initial")]
    operations = [
        migrations.RunSQL(
            "CREATE TRIGGER immutable_history BEFORE UPDATE OR DELETE "
            "ON notifications_eventwithdrawal FOR EACH ROW "
            "EXECUTE FUNCTION anspruchradar_immutable_history();",
            "DROP TRIGGER immutable_history ON notifications_eventwithdrawal;",
        )
    ]
