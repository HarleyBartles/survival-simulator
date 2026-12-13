from django.db import migrations, models
from django.db.models import F, Q


def backfill_offer_expiry(apps, schema_editor):
    database = schema_editor.connection.alias
    Run = apps.get_model("world", "Run")
    StaffRoomOffer = apps.get_model("world", "StaffRoomOffer")
    batch = []
    for offer in StaffRoomOffer.objects.using(database).select_related("run").iterator(chunk_size=500):
        run = offer.run
        if offer.status == "pending":
            expires_at = max(run.simulation_time, offer.offered_at) + run.staff_room_offer_response_seconds
        else:
            if offer.responded_at is None:
                raise RuntimeError(
                    f"Terminal staff room offer {offer.pk} has no response time; refusing unsafe backfill"
                )
            expires_at = max(
                offer.offered_at + run.staff_room_offer_response_seconds,
                offer.responded_at + 1,
            )
        offer.expires_at = expires_at
        batch.append(offer)
        if len(batch) >= 500:
            StaffRoomOffer.objects.using(database).bulk_update(batch, ["expires_at"])
            batch.clear()
    if batch:
        StaffRoomOffer.objects.using(database).bulk_update(batch, ["expires_at"])


class Migration(migrations.Migration):
    dependencies = [
        ("world", "0048_per_run_schedule_and_observation_end"),
    ]

    operations = [
        migrations.AddField(
            model_name="run",
            name="staff_room_offer_response_seconds",
            field=models.PositiveBigIntegerField(default=900),
        ),
        migrations.AddField(
            model_name="staffroomoffer",
            name="expires_at",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="staffroomoffer",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("accepted", "Accepted"),
                    ("declined", "Declined"),
                    ("unavailable", "Unavailable"),
                    ("expired", "Expired"),
                ],
                default="pending",
                max_length=16,
            ),
        ),
        migrations.RunPython(backfill_offer_expiry, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="staffroomoffer",
            name="expires_at",
            field=models.PositiveBigIntegerField(),
        ),
        migrations.RemoveConstraint(
            model_name="staffroomoffer",
            name="staff_room_offer_response_matches_status",
        ),
        migrations.AddConstraint(
            model_name="staffroomoffer",
            constraint=models.CheckConstraint(
                condition=(
                    Q(status__in=["pending", "expired"], responded_at__isnull=True)
                    | Q(
                        status__in=["accepted", "declined", "unavailable"],
                        responded_at__isnull=False,
                        responded_at__lt=F("expires_at"),
                    )
                ),
                name="staff_room_offer_response_matches_status",
            ),
        ),
        migrations.AddConstraint(
            model_name="staffroomoffer",
            constraint=models.CheckConstraint(
                condition=Q(expires_at__gt=F("offered_at")),
                name="staff_room_offer_expiry_after_offer",
            ),
        ),
        migrations.AddConstraint(
            model_name="run",
            constraint=models.CheckConstraint(
                condition=Q(staff_room_offer_response_seconds__gt=0),
                name="run_staff_room_offer_response_positive",
            ),
        ),
    ]
