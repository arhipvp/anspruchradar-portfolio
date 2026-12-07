from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("measurement", "0001_initial"),
        ("cases", "0009_casedraft_indexing_approved_and_more"),
    ]
    operations = [
        migrations.RunSQL(
            "CREATE TRIGGER measurement_withdrawal_no_update "
            "BEFORE UPDATE ON measurement_withdrawal "
            "FOR EACH ROW EXECUTE FUNCTION anspruchradar_immutable_history();",
            "DROP TRIGGER measurement_withdrawal_no_update ON measurement_withdrawal;",
        )
    ]
