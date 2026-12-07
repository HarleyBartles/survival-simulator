from django.db import migrations, models
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('simulation', '0005_workerheartbeat_capabilities_seen_at_and_more')]

    operations = [
        migrations.AddField(model_name='moment', name='created_at',
                            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
                            preserve_default=False),
        migrations.AddField(model_name='moment', name='committed_at',
                            field=models.DateTimeField(blank=True, null=True)),
    ]
