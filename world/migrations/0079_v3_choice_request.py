import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("world", "0078_remove_v3restaurantorder_v3_restaurant_preparation_due_matches_status_and_more")]

    operations = [
        migrations.CreateModel(
            name="V3ChoiceRequest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("request_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("source_revision", models.PositiveIntegerField()),
                ("packet", models.JSONField()),
                ("status", models.CharField(choices=[("frozen", "Frozen"), ("answered", "Answered"), ("applied", "Applied"), ("stale", "Stale")], default="frozen", max_length=16)),
                ("answer", models.JSONField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("person", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="v3_choices", to="world.person")),
                ("run", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="v3_choices", to="world.run")),
            ],
        ),
        migrations.AddConstraint(
            model_name="v3choicerequest",
            constraint=models.UniqueConstraint(fields=("run", "person", "source_revision"), name="v3_one_choice_person_revision"),
        ),
    ]
