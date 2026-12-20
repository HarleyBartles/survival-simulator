from collections import Counter
from dataclasses import replace

from django.db import IntegrityError, transaction
from django.test import TestCase
from pydantic import ValidationError

from world.codex import (DepartmentName, PersonState, StaffJobName, StaffProfile,
                         StaffScheduleName, StaffShiftName, STAFF_SCHEDULE_DEFINITIONS)
from world.models import Person
from world.scenario import STAFF_ROSTER, create_storm_hotel_run, validate_staff_roster
from world.scenario_contract import STAFF_SERVICE_COVERAGE_WINDOWS
from world.services import _person_state, _staff_profile


class StaffIdentityTests(TestCase):
    def test_hundred_person_roster_has_catalogued_jobs_and_expected_supervisors(self):
        run = create_storm_hotel_run(person_count=100, seed=3812)
        people = {person.code: person for person in run.people.select_related("supervisor")}
        staff = [person for person in people.values() if person.role == "staff"]

        self.assertEqual(len(staff), 11)
        self.assertEqual(sum(person.role == "guest" for person in people.values()), 89)
        self.assertEqual(Counter(person.job_code for person in staff), {
            StaffJobName.HOTEL_MANAGER.value: 1,
            StaffJobName.RECEPTIONIST.value: 2,
            StaffJobName.HOUSEKEEPER.value: 1,
            StaffJobName.SECURITY_OFFICER.value: 2,
            StaffJobName.HEAD_CHEF.value: 1,
            StaffJobName.COOK.value: 4,
        })
        self.assertIsNone(people["staff-manager"].supervisor)
        manager_reports = {person.code for person in staff if person.supervisor_id == people["staff-manager"].id}
        self.assertEqual(manager_reports, {
            "staff-reception", "staff-reception-2", "staff-housekeeping", "staff-security-1",
            "staff-security-2", "staff-head-chef",
        })
        cook_reports = {person.code for person in staff
                        if person.supervisor_id == people["staff-head-chef"].id}
        self.assertEqual(cook_reports, {f"staff-cook-{index}" for index in range(1, 5)})
        self.assertTrue(all(person.job_code is None and person.supervisor_id is None
                            for person in people.values() if person.role == "guest"))

    def test_hotel_run_assigns_a_schedule_to_every_staff_member_only(self):
        run = create_storm_hotel_run(person_count=100, seed=3813)
        staff = list(run.people.filter(role="staff"))
        guests = list(run.people.filter(role="guest"))

        self.assertEqual(len(staff), 11)
        self.assertTrue(all(person.staff_schedule_code for person in staff))
        self.assertTrue(all(person.staff_schedule_code is None for person in guests))

    def test_database_rejects_a_schedule_for_a_guest_and_an_unknown_schedule(self):
        run = create_storm_hotel_run(person_count=12, seed=3814)
        staff = run.people.filter(role="staff").order_by("code").first()
        guest = run.people.get(role="guest")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Person.objects.filter(pk=guest.pk).update(
                    staff_schedule_code=staff.staff_schedule_code)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Person.objects.filter(pk=staff.pk).update(staff_schedule_code="unlisted_schedule")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Person.objects.filter(pk=staff.pk).update(staff_schedule_code=None)

    def test_roster_has_day_and_overnight_coverage_for_service_roles(self):
        by_code = {member.code: member for member in STAFF_ROSTER}
        self.assertEqual(Counter(STAFF_SCHEDULE_DEFINITIONS[member.schedule_code].shift
                                 for member in STAFF_ROSTER), {
            StaffShiftName.DAY: 7,
            StaffShiftName.OVERNIGHT: 4,
        })
        self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code["staff-reception"].schedule_code].shift,
                         StaffShiftName.DAY)
        self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code["staff-reception-2"].schedule_code].shift,
                         StaffShiftName.OVERNIGHT)
        self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code["staff-security-1"].schedule_code].shift,
                         StaffShiftName.DAY)
        self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code["staff-security-2"].schedule_code].shift,
                         StaffShiftName.OVERNIGHT)
        for code in ("staff-cook-1", "staff-cook-2"):
            self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code[code].schedule_code].shift,
                             StaffShiftName.DAY)
        for code in ("staff-cook-3", "staff-cook-4"):
            self.assertEqual(STAFF_SCHEDULE_DEFINITIONS[by_code[code].schedule_code].shift,
                             StaffShiftName.OVERNIGHT)

    def test_each_meal_service_window_has_a_cook_not_on_break(self):
        by_code = {member.code: member for member in STAFF_ROSTER}
        cook_codes_by_window = (
            ("staff-cook-1", "staff-cook-2"),
            ("staff-cook-1", "staff-cook-2"),
            ("staff-cook-3", "staff-cook-4"),
        )
        for ((_, (window_start, window_end)), cook_codes) in zip(
                STAFF_SERVICE_COVERAGE_WINDOWS, cook_codes_by_window, strict=True):
            for code in cook_codes:
                schedule = STAFF_SCHEDULE_DEFINITIONS[by_code[code].schedule_code]
                self.assertFalse(schedule.break_start_seconds < window_end
                                 and schedule.break_end_seconds > window_start,
                                 f"{code} is scheduled for break during {window_start}-{window_end}")

    def test_roster_rejects_a_schedule_for_an_incompatible_job(self):
        changed = [
            replace(member, schedule_code=StaffScheduleName.DAY_COOK_EARLY)
            if member.code == "staff-reception-2" else
            replace(member, schedule_code=StaffScheduleName.OVERNIGHT_RECEPTIONIST)
            if member.code == "staff-cook-1" else member
            for member in STAFF_ROSTER
        ]

        with self.assertRaisesRegex(ValueError, "schedule does not match the job"):
            validate_staff_roster(changed)

    def test_staff_decision_profile_contains_only_own_role_and_direct_supervisor(self):
        run = create_storm_hotel_run(person_count=12, seed=44)
        cook = run.people.select_related("supervisor").get(code="staff-cook-1")
        manager = run.people.select_related("supervisor").get(code="staff-manager")
        guest = run.people.get(role="guest")

        profile = _person_state(cook).model_dump(mode="json")["staff_profile"]
        self.assertEqual(profile, {
            "job_code": "cook",
            "title": "Cook",
            "department": "kitchen",
            "reports_to": {"id": "staff-head-chef", "name": cook.supervisor.name,
                           "job_code": "head_chef"},
            "schedule_code": "day_cook_early",
            "shift_code": "day",
            "duty_state": "off_shift",
            "remaining_shift_seconds": 0,
            "break_start_seconds": 36_000,
            "break_end_seconds": 39_600,
        })
        self.assertEqual(_person_state(manager).staff_profile.reports_to, None)
        self.assertIsNone(_person_state(guest).staff_profile)
        self.assertNotIn("direct_reports", profile)
        self.assertNotIn("location", profile)
        self.assertNotIn("needs", profile)
        self.assertNotIn("activity", profile)
        self.assertNotIn("known_evidence", profile)

    def test_staff_display_values_cannot_drift_from_the_job_catalog(self):
        with self.assertRaisesRegex(ValueError, "canonical job catalog"):
            StaffProfile(job_code=StaffJobName.COOK, title="Chef", department=DepartmentName.KITCHEN,
                         reports_to=None)

    def test_staff_profile_rejects_unknown_job_codes(self):
        with self.assertRaises(ValidationError):
            StaffProfile(job_code="bellhop", title="Bellhop", department=DepartmentName.MANAGEMENT,
                         reports_to=None)

    def test_non_manager_packet_requires_its_declared_direct_supervisor(self):
        run = create_storm_hotel_run(person_count=12, seed=45)
        cook = run.people.select_related("supervisor").get(code="staff-cook-1")
        packet_person = _person_state(cook).model_dump(mode="json")
        packet_person["staff_profile"]["reports_to"] = None

        with self.assertRaisesRegex(ValidationError, "identify its direct supervisor"):
            PersonState.model_validate(packet_person)

    def test_staff_profile_rejects_a_supervisor_from_another_run(self):
        first_run = create_storm_hotel_run(person_count=12, seed=46)
        second_run = create_storm_hotel_run(person_count=12, seed=47)
        cook = first_run.people.get(code="staff-cook-1")
        cook.supervisor = second_run.people.get(code="staff-head-chef")
        cook.save(update_fields=["supervisor"])
        cook = first_run.people.select_related("supervisor").get(code="staff-cook-1")

        with self.assertRaisesRegex(ValueError, "same run and staff roster"):
            _staff_profile(cook)

    def test_staff_roster_rejects_a_reporting_cycle(self):
        cyclic = [
            replace(member, supervisor_code="staff-cook-1")
            if member.code == "staff-head-chef" else member
            for member in STAFF_ROSTER
        ]

        with self.assertRaisesRegex(ValueError, "cannot contain a cycle"):
            validate_staff_roster(cyclic)

    def test_staff_roster_rejects_self_reporting(self):
        self_reporting = [
            replace(member, supervisor_code=member.code)
            if member.code == "staff-reception" else member
            for member in STAFF_ROSTER
        ]

        with self.assertRaisesRegex(ValueError, "cannot supervise themself"):
            validate_staff_roster(self_reporting)
