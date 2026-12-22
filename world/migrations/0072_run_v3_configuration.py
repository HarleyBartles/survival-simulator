from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0071_run_execution_version"),
    ]

    operations = [
        migrations.AddField(
            model_name="run",
            name="v3_configuration",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
