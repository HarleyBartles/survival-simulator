"""API contract for the profiler-only Stage 6 capacity-study setup."""

import json
from unittest.mock import patch

from django.test import TestCase
from django.test import SimpleTestCase
from django.urls import reverse

from world.codex import StaffJobName, StaffScheduleName
from world.models import Person, Run


def capacity_study_roster(*, cook_treatment=False, reception_treatment=False,
                          housekeeping_treatment=False):
    manager = "staff-manager"
    head_chef = "staff-head-chef"
    roster = [
        {"code": manager, "job_code": StaffJobName.HOTEL_MANAGER.value,
         "schedule_code": StaffScheduleName.DAY_MANAGER.value, "supervisor_code": None},
        {"code": "staff-reception-day", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.DAY_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-reception-night", "job_code": StaffJobName.RECEPTIONIST.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_RECEPTIONIST.value, "supervisor_code": manager},
        {"code": "staff-security-day", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.DAY_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-security-night", "job_code": StaffJobName.SECURITY_OFFICER.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_SECURITY.value, "supervisor_code": manager},
        {"code": "staff-housekeeper-day", "job_code": StaffJobName.HOUSEKEEPER.value,
         "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value, "supervisor_code": manager},
        {"code": head_chef, "job_code": StaffJobName.HEAD_CHEF.value,
         "schedule_code": StaffScheduleName.DAY_HEAD_CHEF.value, "supervisor_code": manager},
        {"code": "staff-cook-day-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value, "supervisor_code": head_chef},
        {"code": "staff-cook-night-early", "job_code": StaffJobName.COOK.value,
         "schedule_code": StaffScheduleName.OVERNIGHT_COOK_EARLY.value,
         "supervisor_code": head_chef},
    ]
    if cook_treatment:
        roster.extend([
            {"code": "staff-cook-day-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.DAY_COOK_LATE.value,
             "supervisor_code": head_chef},
            {"code": "staff-cook-night-late", "job_code": StaffJobName.COOK.value,
             "schedule_code": StaffScheduleName.OVERNIGHT_COOK_LATE.value,
             "supervisor_code": head_chef},
        ])
    if reception_treatment:
        for code, schedule_code in (
            ("staff-reception-day-2", StaffScheduleName.DAY_RECEPTIONIST),
            ("staff-reception-night-2", StaffScheduleName.OVERNIGHT_RECEPTIONIST),
        ):
            roster.append({"code": code, "job_code": StaffJobName.RECEPTIONIST.value,
                           "schedule_code": schedule_code.value, "supervisor_code": manager})
    if housekeeping_treatment:
        roster.append({"code": "staff-housekeeper-day-2",
                       "job_code": StaffJobName.HOUSEKEEPER.value,
                       "schedule_code": StaffScheduleName.DAY_HOUSEKEEPER.value,
                       "supervisor_code": manager})
    return roster


class CapacityStudyRunApiTests(TestCase):
    def create_payload(self, guest_count, **overrides):
        payload = {
            "provider": "scripted",
            "scenario": "capacity_study",
            "guest_count": guest_count,
            "staff_roster": capacity_study_roster(),
            "schedule": {},
            "seed": 812340,
        }
        payload.update(overrides)
        return payload

    def test_independent_guest_points_and_typed_roster_persist_through_create_and_detail(self):
        for guest_count in (60, 80):
            with self.subTest(guest_count=guest_count):
                response = self.client.post(
                    reverse("run-list"),
                    data=json.dumps(self.create_payload(guest_count)),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 201, response.json())
                created = response.json()
                run = Run.objects.get(pk=created["id"])
                persisted_staff = list(run.people.filter(role=Person.Role.STAFF).values_list(
                    "code", "job_code", "staff_schedule_code", "supervisor__code",
                ))
                self.assertEqual(run.scenario, "capacity_study")
                self.assertEqual(run.guest_count, guest_count)
                self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), guest_count)
                self.assertEqual(run.people.count(), guest_count + len(capacity_study_roster()))
                self.assertEqual(
                    set(persisted_staff),
                    {(entry["code"], entry["job_code"], entry["schedule_code"],
                      entry["supervisor_code"])
                     for entry in capacity_study_roster()},
                )
                expected_counts = [
                    {"job_code": job_code, "schedule_code": schedule_code, "count": count}
                    for (job_code, schedule_code), count in sorted({
                        (entry["job_code"], entry["schedule_code"]): sum(
                            item["job_code"] == entry["job_code"]
                            and item["schedule_code"] == entry["schedule_code"]
                            for item in capacity_study_roster()
                        )
                        for entry in capacity_study_roster()
                    }.items())
                ]
                for body in (created, self.client.get(
                        reverse("run-detail", args=[run.pk])).json()):
                    self.assertEqual(body["selected_guest_count"], guest_count)
                    self.assertEqual(body["guest_count"], guest_count)
                    self.assertEqual(body["total_count"], guest_count + len(capacity_study_roster()))
                    self.assertEqual(body["staff_count"], len(capacity_study_roster()))
                    self.assertEqual(body["staff_counts_by_job_schedule"], expected_counts)

    def test_profiler_catalog_is_separate_from_the_ordinary_ui_scenario_list(self):
        response = self.client.get(reverse("scenario-configuration"))
        self.assertEqual(response.status_code, 200)
        configuration = response.json()
        ui_scenario_codes = {item["code"] for item in configuration["scenarios"]}
        self.assertNotIn("capacity_study", ui_scenario_codes)
        self.assertEqual(ui_scenario_codes, {"storm_hotel"})
        tooling = self.client.get(reverse("scenario-configuration"), {"audience": "tooling"}).json()
        tooling_scenario_codes = {item["code"] for item in tooling["scenarios"]}
        self.assertIn("ratio_staffed_hotel", tooling_scenario_codes)
        self.assertEqual(len(configuration["profiler_scenarios"]), 1)
        study = configuration["profiler_scenarios"][0]
        self.assertEqual(study["code"], "capacity_study")
        self.assertEqual(study["guest_count_values"], [60, 80])
        self.assertTrue(study["typed_staff_roster_required"])
        self.assertFalse(study["guest_count_derived_from_staff"])
        self.assertEqual(study["population_formula"], "guest_count + staff_count")
        self.assertEqual(
            {(item["job_code"], item["schedule_code"], item["count"])
             for item in study["required_staff_by_schedule"]},
            {("hotel_manager", "day_manager", 1),
             ("security_officer", "day_security", 1),
             ("security_officer", "overnight_security", 1),
             ("head_chef", "day_head_chef", 1)},
        )
        self.assertEqual(
            {(item["job_code"], item["schedule_code"], item["baseline_count"],
              tuple(item["count_values"])) for item in study["variable_staff_by_schedule"]},
            {("receptionist", "day_receptionist", 1, (1, 2)),
             ("receptionist", "overnight_receptionist", 1, (1, 2)),
             ("housekeeper", "day_housekeeper", 1, (1, 2))},
        )
        self.assertEqual(
            {item["code"] for item in study["cook_roster_shapes"]},
            {"one_cook_per_shift", "two_cooks_per_shift"},
        )

    def test_invalid_capacity_inputs_are_rejected_before_create_run(self):
        missing_guest_count = self.create_payload(60)
        missing_guest_count.pop("guest_count")
        missing_seed = self.create_payload(60)
        missing_seed.pop("seed")
        missing_staff_roster = self.create_payload(60)
        missing_staff_roster.pop("staff_roster")
        invalid_payloads = [
            missing_guest_count,
            missing_seed,
            self.create_payload(60, seed=None),
            self.create_payload(None),
            self.create_payload(100),
            self.create_payload("60"),
            self.create_payload(60, person_count=69),
            missing_staff_roster,
            self.create_payload(60, staff_roster=None),
            self.create_payload(60, schedule=None),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster(),
                {**capacity_study_roster()[1], "code": "staff-reception-day-2"},
                {**capacity_study_roster()[1], "code": "staff-reception-day-3"},
            ]),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster()[:2],
                {**capacity_study_roster()[2], "code": "staff-reception-day"},
                *capacity_study_roster()[3:],
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "job_code": "unlisted_job"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": "unlisted_schedule"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": StaffScheduleName.DAY_COOK_LATE.value}
                if entry["code"] == "staff-cook-day-early" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "supervisor_code": "missing-manager"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                {**entry, "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value}
                if entry["code"] == "staff-reception-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=capacity_study_roster()[:-1]),
            self.create_payload(60, staff_roster=[
                {**entry, "code": "guest-060"}
                if entry["code"] == "staff-security-day" else entry
                for entry in capacity_study_roster()
            ]),
            self.create_payload(60, staff_roster=[
                *capacity_study_roster(),
                {"code": "staff-extra", "job_code": StaffJobName.SECURITY_OFFICER.value,
                 "schedule_code": StaffScheduleName.DAY_SECURITY.value,
                 "supervisor_code": "staff-manager"},
            ]),
        ]
        for case, payload in enumerate(invalid_payloads):
            with self.subTest(case=case):
                before = Run.objects.count()
                with patch("world.views.create_run") as create_run:
                    response = self.client.post(
                        reverse("run-list"), data=json.dumps(payload),
                        content_type="application/json",
                    )
                self.assertEqual(response.status_code, 400, response.json())
                self.assertEqual(Run.objects.count(), before)
                create_run.assert_not_called()

    def test_ratio_scenario_rejects_independent_guest_count_before_persistence(self):
        from world.test_staff_roster_coverage import roster_fixture

        payload = {
            "provider": "scripted",
            "scenario": "ratio_staffed_hotel",
            "guest_count": 60,
            "staff_roster": [member.model_dump(mode="json") for member in roster_fixture()],
        }
        before = Run.objects.count()
        response = self.client.post(
            reverse("run-list"), data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Run.objects.count(), before)


class CapacityStudyRosterValidationTests(SimpleTestCase):
    def test_supported_role_comparison_rosters_are_accepted(self):
        from world.capacity_study import validate_capacity_study_roster
        from world.roster_validation import StaffRosterValidationRequest
        from world.run_schedule import resolve_run_schedule

        for case, roster in enumerate((
            capacity_study_roster(cook_treatment=True),
            capacity_study_roster(reception_treatment=True),
            capacity_study_roster(housekeeping_treatment=True),
        )):
            with self.subTest(case=case):
                typed = StaffRosterValidationRequest.model_validate({
                    "staff_roster": roster,
                    "schedule": {},
                })
                result = validate_capacity_study_roster(
                    typed.staff_roster, guest_count=60,
                    schedule=resolve_run_schedule(typed.schedule), population_limit=112,
                )
                self.assertEqual(
                    [member.code for member in result],
                    [member["code"] for member in roster],
                )
