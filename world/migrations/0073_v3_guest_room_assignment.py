import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0072_run_v3_configuration"),
    ]

    operations = [
        migrations.CreateModel(
            name="V3GuestRoomAssignment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("assigned_at", models.PositiveBigIntegerField()),
                ("person", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="v3_room_assignment", to="world.person")),
                ("room", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="v3_guest_assignments", to="world.location")),
                ("run", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="v3_guest_room_assignments", to="world.run")),
            ],
        ),
        migrations.AddConstraint(
            model_name="v3guestroomassignment",
            constraint=models.UniqueConstraint(fields=("run", "room"), name="v3_guest_room_single_assignment"),
        ),
        migrations.AddConstraint(
            model_name="v3guestroomassignment",
            constraint=models.CheckConstraint(condition=models.Q(("assigned_at__gte", 0)), name="v3_guest_room_assignment_time_valid"),
        ),
    ]
