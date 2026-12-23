import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("world", "0073_v3_guest_room_assignment")]

    operations = [
        migrations.CreateModel(
            name="V3RestaurantOrder",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("arrival_order", models.PositiveBigIntegerField()),
                ("arrived_at", models.PositiveBigIntegerField()),
                ("patience_deadline", models.PositiveBigIntegerField()),
                ("status", models.CharField(choices=[("waiting", "Waiting for a table"), ("seated", "Seated"), ("preparing", "Preparing"), ("ready", "Ready"), ("served", "Served"), ("left", "Left before preparation"), ("burned", "Burned")], default="waiting", max_length=16)),
                ("ordered_at", models.PositiveBigIntegerField(blank=True, null=True)),
                ("preparation_due_at", models.PositiveBigIntegerField(blank=True, null=True)),
                ("meal_outcome", models.CharField(blank=True, default="", max_length=16)),
                ("person", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="v3_restaurant_orders", to="world.person")),
                ("run", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="v3_restaurant_orders", to="world.run")),
                ("table", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="v3_orders", to="world.restauranttable")),
            ],
        ),
        migrations.AddConstraint(
            model_name="v3restaurantorder",
            constraint=models.UniqueConstraint(fields=("run", "arrival_order"), name="v3_restaurant_arrival_order_unique"),
        ),
        migrations.AddConstraint(
            model_name="v3restaurantorder",
            constraint=models.CheckConstraint(condition=models.Q(("patience_deadline__gte", models.F("arrived_at"))), name="v3_restaurant_patience_after_arrival"),
        ),
        migrations.AddConstraint(
            model_name="v3restaurantorder",
            constraint=models.CheckConstraint(condition=models.Q(models.Q(("ordered_at__isnull", False), ("preparation_due_at__isnull", False), ("status", "preparing")), models.Q(("status__in", ["waiting", "seated", "ready", "served", "left", "burned"])), _connector="OR"), name="v3_restaurant_preparation_due_matches_status"),
        ),
    ]
