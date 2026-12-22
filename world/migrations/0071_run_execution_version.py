from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0070_provider_attempt_history"),
    ]

    operations = [
        migrations.AddField(
            model_name="run",
            name="execution_version",
            field=models.CharField(
                choices=[("v2", "V2 historical execution"), ("v3", "V3 Run-owned simulation")],
                default="v2",
                max_length=2,
            ),
        ),
    ]
