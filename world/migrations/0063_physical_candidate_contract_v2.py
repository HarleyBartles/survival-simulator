from django.db import migrations, models
from django.db.models import F


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0062_connection_dynamic_lock_state"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="run",
            name="run_phys_candidate_coverage_consistent",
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
                        physical_candidate_contract_version__in=(1, 2),
                        physical_candidate_coverage_from__isnull=False,
                        physical_candidate_coverage_from_sequence__isnull=False,
                        physical_candidate_coverage_through__isnull=False,
                        physical_candidate_coverage_through_sequence__isnull=False,
                        physical_candidate_coverage_through__gte=F(
                            "physical_candidate_coverage_from"
                        ),
                    )
                ),
                name="run_phys_candidate_coverage_consistent",
            ),
        ),
    ]
