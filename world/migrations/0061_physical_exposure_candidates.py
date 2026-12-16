# Generated for source-linked physical co-presence candidates.
import django.db.models.deletion
from django.db import migrations, models
from django.db.models import F


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0060_activity_departure_recorded_route_index"),
    ]

    operations = [
        migrations.AddField(
            model_name="run",
            name="physical_candidate_contract_version",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="run",
            name="physical_candidate_coverage_from",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="run",
            name="physical_candidate_coverage_from_sequence",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="run",
            name="physical_candidate_coverage_through",
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="run",
            name="physical_candidate_coverage_through_sequence",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="run",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(
                        physical_candidate_contract_version__isnull=True,
                        physical_candidate_coverage_from__isnull=True,
                        physical_candidate_coverage_from_sequence__isnull=True,
                        physical_candidate_coverage_through__isnull=True,
                        physical_candidate_coverage_through_sequence__isnull=True,
                    )
                    | models.Q(
                        physical_candidate_contract_version=1,
                        physical_candidate_coverage_from__isnull=False,
                        physical_candidate_coverage_from_sequence__isnull=False,
                        physical_candidate_coverage_through__isnull=False,
                        physical_candidate_coverage_through_sequence__isnull=False,
                        physical_candidate_coverage_through__gte=F("physical_candidate_coverage_from"),
                    )
                ),
                name="run_phys_candidate_coverage_consistent",
            ),
        ),
        migrations.CreateModel(
            name="PhysicalExposureCandidate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("candidate_at", models.PositiveBigIntegerField()),
                ("location", models.ForeignKey(
                    on_delete=django.db.models.deletion.RESTRICT,
                    related_name="physical_exposure_candidates", to="world.location",
                )),
                ("recipient", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="physical_exposure_candidates", to="world.person",
                )),
                ("run", models.ForeignKey(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="physical_exposure_candidates", to="world.run",
                )),
                ("source_event", models.ForeignKey(
                    on_delete=django.db.models.deletion.RESTRICT,
                    related_name="physical_exposure_candidates", to="world.worldevent",
                )),
            ],
        ),
        migrations.AddConstraint(
            model_name="physicalexposurecandidate",
            constraint=models.UniqueConstraint(
                fields=("run", "source_event", "recipient"), name="phys_candidate_once",
            ),
        ),
        migrations.AddIndex(
            model_name="physicalexposurecandidate",
            index=models.Index(
                fields=["run", "recipient", "candidate_at"], name="phys_candidate_owner_time",
            ),
        ),
    ]
