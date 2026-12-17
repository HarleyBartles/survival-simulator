from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0064_run_guest_room_cleaning_seconds"),
    ]

    operations = [
        migrations.AddField(
            model_name="run",
            name="guest_count",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="run",
            constraint=models.CheckConstraint(
                condition=(Q(scenario="capacity_study", guest_count__in=(60, 80))
                           | (~Q(scenario="capacity_study") & Q(guest_count__isnull=True))),
                name="run_capacity_guest_count_consistent",
            ),
        ),
    ]
