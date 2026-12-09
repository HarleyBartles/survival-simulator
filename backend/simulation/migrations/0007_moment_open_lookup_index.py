from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('simulation', '0006_moment_commit_timing'),
    ]

    operations = [
        migrations.AddIndex(
            model_name='moment',
            index=models.Index(fields=['run', 'status', 'id'], name='moment_run_status_id_idx'),
        ),
    ]
