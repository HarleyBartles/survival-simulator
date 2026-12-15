from django.test import SimpleTestCase
from django.db.migrations.loader import MigrationLoader

from world.codex import (
    DepartmentName,
    StaffFamilyName,
    StaffJobName,
    StaffScheduleName,
    StaffShiftName,
    STAFF_JOB_DEFINITIONS,
    STAFF_JOB_FAMILY,
    STAFF_SCHEDULE_DEFINITIONS,
    validate_staff_job_family_catalog,
)
from world.models import Person


HOUR = 60 * 60


class StaffCatalogTests(SimpleTestCase):
    def test_every_typed_job_has_one_of_the_eight_family_codes(self):
        expected = {
            StaffJobName.HOTEL_MANAGER: StaffFamilyName.MANAGEMENT,
            StaffJobName.DEPUTY_MANAGER: StaffFamilyName.MANAGEMENT,
            StaffJobName.RECEPTIONIST: StaffFamilyName.RECEPTION,
            StaffJobName.HOUSEKEEPER: StaffFamilyName.HOUSEKEEPING,
            StaffJobName.SECURITY_OFFICER: StaffFamilyName.SECURITY,
            StaffJobName.HEAD_CHEF: StaffFamilyName.KITCHEN,
            StaffJobName.COOK: StaffFamilyName.KITCHEN,
            StaffJobName.RESTAURANT_BAR_ATTENDANT: StaffFamilyName.RESTAURANT_BAR,
            StaffJobName.MAINTENANCE_TECHNICIAN: StaffFamilyName.MAINTENANCE,
            StaffJobName.FIRST_AID_ATTENDANT: StaffFamilyName.FIRST_AID,
        }

        self.assertEqual(STAFF_JOB_FAMILY, expected)
        self.assertEqual(len(set(STAFF_JOB_FAMILY.values())), 8)

    def test_family_catalog_rejects_an_omitted_job_mapping(self):
        incomplete = dict(STAFF_JOB_FAMILY)
        incomplete.pop(StaffJobName.FIRST_AID_ATTENDANT)

        with self.assertRaisesRegex(ValueError, "cover every typed staff job"):
            validate_staff_job_family_catalog(incomplete)

    def test_family_catalog_rejects_mapping_that_omits_a_family(self):
        incomplete = {job: StaffFamilyName.MANAGEMENT for job in StaffJobName}

        with self.assertRaisesRegex(ValueError, "represent all eight typed families"):
            validate_staff_job_family_catalog(incomplete)

    def test_person_choice_metadata_exposes_the_full_typed_catalog(self):
        job_values = {value for value, _ in Person._meta.get_field("job_code").choices}
        schedule_values = {
            value for value, _ in Person._meta.get_field("staff_schedule_code").choices
        }

        self.assertEqual(job_values, {job.value for job in StaffJobName})
        self.assertEqual(schedule_values, {schedule.value for schedule in StaffScheduleName})

    def test_migration_state_preserves_the_expanded_person_catalog_without_database_access(self):
        migrated_person = MigrationLoader(None).project_state().apps.get_model("world", "Person")
        migrated_job_values = {
            value for value, _ in migrated_person._meta.get_field("job_code").choices
        }
        migrated_schedule_values = {
            value for value, _ in migrated_person._meta.get_field("staff_schedule_code").choices
        }

        self.assertEqual(migrated_job_values, {job.value for job in StaffJobName})
        self.assertEqual(migrated_schedule_values, {schedule.value for schedule in StaffScheduleName})
        current_constraints = {
            constraint.name: constraint.condition
            for constraint in Person._meta.constraints
            if constraint.name in {"person_role_staff_identity", "person_role_staff_schedule"}
        }
        migrated_constraints = {
            constraint.name: constraint.condition
            for constraint in migrated_person._meta.constraints
            if constraint.name in {"person_role_staff_identity", "person_role_staff_schedule"}
        }
        self.assertEqual(migrated_constraints, current_constraints)

    def test_added_jobs_are_identity_only_catalog_entries(self):
        expected = {
            StaffJobName.RESTAURANT_BAR_ATTENDANT:
                ("Restaurant/Bar Attendant", DepartmentName.RESTAURANT_BAR),
            StaffJobName.MAINTENANCE_TECHNICIAN:
                ("Maintenance Technician", DepartmentName.MAINTENANCE),
            StaffJobName.FIRST_AID_ATTENDANT:
                ("First Aid Attendant", DepartmentName.FIRST_AID),
        }
        for job_code, (title, department) in expected.items():
            with self.subTest(job_code=job_code):
                definition = STAFF_JOB_DEFINITIONS[job_code]
                self.assertEqual((definition.title, definition.department), (title, department))

    def test_ratio_templates_have_the_exact_job_shift_and_break_contract(self):
        expected = {
            "r_day_hotel_manager": (StaffJobName.HOTEL_MANAGER, StaffShiftName.DAY, 15, 16),
            "r_swing_deputy": (StaffJobName.DEPUTY_MANAGER, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_deputy": (StaffJobName.DEPUTY_MANAGER, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_reception": (StaffJobName.RECEPTIONIST, StaffShiftName.DAY, 15, 16),
            "r_swing_reception": (StaffJobName.RECEPTIONIST, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_reception": (StaffJobName.RECEPTIONIST, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_cook": (StaffJobName.COOK, StaffShiftName.DAY, 15, 16),
            "r_swing_cook": (StaffJobName.COOK, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_overnight_head_chef": (
                StaffJobName.HEAD_CHEF, StaffShiftName.OVERNIGHT, 23, 24),
            "r_overnight_cook": (
                StaffJobName.COOK, StaffShiftName.OVERNIGHT, 22, 23),
            "r_day_restbar": (
                StaffJobName.RESTAURANT_BAR_ATTENDANT, StaffShiftName.DAY, 15, 16),
            "r_swing_restbar": (
                StaffJobName.RESTAURANT_BAR_ATTENDANT, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_restbar": (
                StaffJobName.RESTAURANT_BAR_ATTENDANT, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_housekeeper": (StaffJobName.HOUSEKEEPER, StaffShiftName.DAY, 15, 16),
            "r_swing_housekeeper": (
                StaffJobName.HOUSEKEEPER, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_housekeeper": (
                StaffJobName.HOUSEKEEPER, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_maintenance": (
                StaffJobName.MAINTENANCE_TECHNICIAN, StaffShiftName.DAY, 15, 16),
            "r_swing_maintenance": (
                StaffJobName.MAINTENANCE_TECHNICIAN, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_maintenance": (
                StaffJobName.MAINTENANCE_TECHNICIAN, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_security": (StaffJobName.SECURITY_OFFICER, StaffShiftName.DAY, 15, 16),
            "r_swing_security": (
                StaffJobName.SECURITY_OFFICER, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_security": (
                StaffJobName.SECURITY_OFFICER, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
            "r_day_firstaid": (StaffJobName.FIRST_AID_ATTENDANT, StaffShiftName.DAY, 15, 16),
            "r_swing_firstaid": (
                StaffJobName.FIRST_AID_ATTENDANT, StaffShiftName.COVERAGE_DAY, 14, 15),
            "r_night_firstaid": (
                StaffJobName.FIRST_AID_ATTENDANT, StaffShiftName.COVERAGE_OVERNIGHT, 6, 7),
        }
        actual_codes = {code.value for code in StaffScheduleName}
        new_codes = {code for code in actual_codes if code.startswith("r_")}
        self.assertEqual(new_codes, set(expected))

        for code, (job_code, shift, break_start, break_end) in expected.items():
            with self.subTest(schedule_code=code):
                self.assertLessEqual(len(code), 32)
                definition = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(code)]
                self.assertEqual(definition.job_code, job_code)
                self.assertEqual(definition.shift, shift)
                self.assertEqual(
                    (definition.break_start_seconds, definition.break_end_seconds),
                    (break_start * HOUR, break_end * HOUR),
                )
