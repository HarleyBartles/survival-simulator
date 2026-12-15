from django.db import migrations, models
from django.db.models import Q


JOB_CHOICES = [
    ("hotel_manager", "Hotel Manager"),
    ("deputy_manager", "Deputy Manager"),
    ("receptionist", "Receptionist"),
    ("housekeeper", "Housekeeper"),
    ("security_officer", "Security Officer"),
    ("head_chef", "Head Chef"),
    ("cook", "Cook"),
    ("restaurant_bar_attendant", "Restaurant/Bar Attendant"),
    ("maintenance_technician", "Maintenance Technician"),
    ("first_aid_attendant", "First Aid Attendant"),
]

SCHEDULE_CHOICES = [
    ("day_manager", "Day Manager"),
    ("overnight_deputy", "Overnight Deputy"),
    ("coverage_late_manager", "Coverage Late Manager"),
    ("coverage_late_deputy", "Coverage Late Deputy"),
    ("day_receptionist", "Day Receptionist"),
    ("day_housekeeper", "Day Housekeeper"),
    ("day_security", "Day Security"),
    ("day_head_chef", "Day Head Chef"),
    ("day_cook_early", "Day Cook Early"),
    ("day_cook_late", "Day Cook Late"),
    ("overnight_receptionist", "Overnight Receptionist"),
    ("overnight_security", "Overnight Security"),
    ("overnight_cook_early", "Overnight Cook Early"),
    ("overnight_cook_late", "Overnight Cook Late"),
    ("r_day_hotel_manager", "R Day Hotel Manager"),
    ("r_swing_deputy", "R Swing Deputy"),
    ("r_night_deputy", "R Night Deputy"),
    ("r_day_reception", "R Day Reception"),
    ("r_swing_reception", "R Swing Reception"),
    ("r_night_reception", "R Night Reception"),
    ("r_day_cook", "R Day Cook"),
    ("r_swing_cook", "R Swing Cook"),
    ("r_overnight_head_chef", "R Overnight Head Chef"),
    ("r_overnight_cook", "R Overnight Cook"),
    ("r_day_restbar", "R Day Restbar"),
    ("r_swing_restbar", "R Swing Restbar"),
    ("r_night_restbar", "R Night Restbar"),
    ("r_day_housekeeper", "R Day Housekeeper"),
    ("r_swing_housekeeper", "R Swing Housekeeper"),
    ("r_night_housekeeper", "R Night Housekeeper"),
    ("r_day_maintenance", "R Day Maintenance"),
    ("r_swing_maintenance", "R Swing Maintenance"),
    ("r_night_maintenance", "R Night Maintenance"),
    ("r_day_security", "R Day Security"),
    ("r_swing_security", "R Swing Security"),
    ("r_night_security", "R Night Security"),
    ("r_day_firstaid", "R Day Firstaid"),
    ("r_swing_firstaid", "R Swing Firstaid"),
    ("r_night_firstaid", "R Night Firstaid"),
]

NON_MANAGER_JOBS = [
    "deputy_manager",
    "receptionist",
    "housekeeper",
    "security_officer",
    "head_chef",
    "cook",
    "restaurant_bar_attendant",
    "maintenance_technician",
    "first_aid_attendant",
]


class Migration(migrations.Migration):

    dependencies = [
        ("world", "0055_alter_receptioninquiryneed_question_code"),
    ]

    operations = [
        migrations.AlterField(
            model_name="person",
            name="job_code",
            field=models.CharField(
                blank=True,
                choices=JOB_CHOICES,
                max_length=32,
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name="person",
            name="staff_schedule_code",
            field=models.CharField(
                blank=True,
                choices=SCHEDULE_CHOICES,
                max_length=32,
                null=True,
            ),
        ),
        migrations.RemoveConstraint(
            model_name="person",
            name="person_role_staff_identity",
        ),
        migrations.AddConstraint(
            model_name="person",
            constraint=models.CheckConstraint(
                condition=(
                    Q(role="guest", job_code__isnull=True, supervisor__isnull=True)
                    | Q(role="staff", job_code="hotel_manager", supervisor__isnull=True)
                    | Q(role="staff", job_code__in=NON_MANAGER_JOBS,
                        supervisor__isnull=False)
                ),
                name="person_role_staff_identity",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="person",
            name="person_role_staff_schedule",
        ),
        migrations.AddConstraint(
            model_name="person",
            constraint=models.CheckConstraint(
                condition=(
                    Q(role="guest", staff_schedule_code__isnull=True)
                    | Q(role="staff", staff_schedule_code__isnull=False,
                        staff_schedule_code__in=[value for value, _ in SCHEDULE_CHOICES])
                ),
                name="person_role_staff_schedule",
            ),
        ),
    ]
