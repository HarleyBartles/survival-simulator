from collections import Counter
from dataclasses import replace

from django.test import TestCase
from pydantic import ValidationError

from world.codex import DepartmentName, PersonState, StaffJobName, StaffProfile
from world.scenario import STAFF_ROSTER, create_storm_hotel_run, validate_staff_roster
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
