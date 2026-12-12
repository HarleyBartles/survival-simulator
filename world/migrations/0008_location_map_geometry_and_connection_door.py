from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0007_alter_activity_open_token_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="location",
            name="map_geometry",
            field=models.JSONField(default=dict),
        ),
        migrations.AddField(
            model_name="location",
            name="occupant_capacity",
            field=models.PositiveSmallIntegerField(default=1),
        ),
        migrations.AddField(
            model_name="connection",
            name="door",
            field=models.JSONField(default=dict),
        ),
    ]
