import json
from unittest.mock import patch

from django.test import SimpleTestCase
from django.test.client import RequestFactory
from django.urls import resolve

from world.codex import StaffJobName, StaffScheduleName
from world.roster_validation import (
    StaffRosterEntry,
    StaffRosterValidationRequest,
    analyze_staff_roster,
)
from world.run_schedule import resolve_run_schedule
from world.views import codex, validate_staff_roster


HOUR = 60 * 60


def roster_fixture(*, omit=None, extra_staff=0):
    people = []

    def add(code, job, schedule, supervisor=None):
        if code != omit:
            people.append(StaffRosterEntry(
                code=code,
                job_code=job,
                schedule_code=schedule,
                supervisor_code=supervisor,
            ))

    add("manager", StaffJobName.HOTEL_MANAGER,
        StaffScheduleName.R_DAY_HOTEL_MANAGER)
    add("deputy-swing", StaffJobName.DEPUTY_MANAGER,
        StaffScheduleName.R_SWING_DEPUTY, "manager")
    add("deputy-night", StaffJobName.DEPUTY_MANAGER,
        StaffScheduleName.R_NIGHT_DEPUTY, "manager")

    add("chef-night", StaffJobName.HEAD_CHEF,
        StaffScheduleName.R_OVERNIGHT_HEAD_CHEF, "manager")
    add("cook-day-early", StaffJobName.COOK,
        StaffScheduleName.DAY_COOK_EARLY, "chef-night")
    add("cook-day-late", StaffJobName.COOK,
        StaffScheduleName.DAY_COOK_LATE, "chef-night")
    add("cook-night", StaffJobName.COOK,
        StaffScheduleName.R_OVERNIGHT_COOK, "chef-night")

    groups = (
        ("reception", StaffJobName.RECEPTIONIST, StaffScheduleName.R_DAY_RECEPTION,
         StaffScheduleName.R_SWING_RECEPTION, StaffScheduleName.R_NIGHT_RECEPTION),
        ("restbar", StaffJobName.RESTAURANT_BAR_ATTENDANT,
         StaffScheduleName.R_DAY_RESTBAR, StaffScheduleName.R_SWING_RESTBAR,
         StaffScheduleName.R_NIGHT_RESTBAR),
        ("housekeeping", StaffJobName.HOUSEKEEPER,
         StaffScheduleName.R_DAY_HOUSEKEEPER, StaffScheduleName.R_SWING_HOUSEKEEPER,
         StaffScheduleName.R_NIGHT_HOUSEKEEPER),
        ("maintenance", StaffJobName.MAINTENANCE_TECHNICIAN,
         StaffScheduleName.R_DAY_MAINTENANCE, StaffScheduleName.R_SWING_MAINTENANCE,
         StaffScheduleName.R_NIGHT_MAINTENANCE),
        ("security", StaffJobName.SECURITY_OFFICER,
         StaffScheduleName.R_DAY_SECURITY, StaffScheduleName.R_SWING_SECURITY,
         StaffScheduleName.R_NIGHT_SECURITY),
        ("firstaid", StaffJobName.FIRST_AID_ATTENDANT,
         StaffScheduleName.R_DAY_FIRSTAID, StaffScheduleName.R_SWING_FIRSTAID,
         StaffScheduleName.R_NIGHT_FIRSTAID),
    )
    for family, job, day, swing, night in groups:
        add(f"{family}-day", job, day, "manager")
        add(f"{family}-swing", job, swing, "manager")
        add(f"{family}-night", job, night, "manager")

    for index in range(extra_staff):
        people.append(StaffRosterEntry(
            code=f"firstaid-extra-{index}",
            job_code=StaffJobName.FIRST_AID_ATTENDANT,
            schedule_code=StaffScheduleName.R_DAY_FIRSTAID,
            supervisor_code="manager",
        ))
    return people


class StaffRosterCoverageTests(SimpleTestCase):
    def test_25_staff_four_person_kitchen_roster_covers_each_family_and_cook_meal(self):
        result = analyze_staff_roster(roster_fixture())

        self.assertEqual((result.staff_count, result.guest_count, result.total_count),
                         (25, 100, 125))
        self.assertEqual(result.family_gaps, ())
        self.assertEqual(result.cook_window_gaps, ())
        self.assertEqual(result.structural_errors, ())
        self.assertEqual(result.current_run_person_limit, 112)
        self.assertFalse(result.within_current_run_person_limit)
        self.assertTrue(result.ratio_run_creation_supported)
        self.assertEqual(result.resolved_staff_room_count, 9)

    def test_missing_family_cohort_reports_exact_uncovered_period(self):
        result = analyze_staff_roster(roster_fixture(omit="security-swing"))

        security_gaps = [gap for gap in result.family_gaps
                         if gap.family_code.value == "security"]
        self.assertEqual(
            [(gap.start_seconds // HOUR, gap.end_seconds // HOUR)
             for gap in security_gaps],
            [(15, 16), (18, 20)],
        )

    def test_20_staff_candidate_reports_handoff_gaps_instead_of_claiming_full_coverage(self):
        roster = roster_fixture()
        roster = [member for member in roster if member.code not in {
            "reception-swing", "restbar-swing", "housekeeping-swing", "maintenance-swing",
            "firstaid-swing",
        }]

        result = analyze_staff_roster(roster)

        self.assertEqual(result.staff_count, 20)
        gaps_by_family = {}
        for gap in result.family_gaps:
            gaps_by_family.setdefault(gap.family_code.value, []).append(
                (gap.start_seconds // HOUR, gap.end_seconds // HOUR),
            )
        self.assertEqual(set(gaps_by_family), {
            "reception", "restaurant_bar", "housekeeping", "maintenance", "first_aid",
        })
        for family in {"reception", "restaurant_bar", "housekeeping", "maintenance", "first_aid"}:
            self.assertEqual(gaps_by_family[family], [(15, 16), (18, 20)])

    def test_head_chef_does_not_count_as_a_cook_during_meal_service(self):
        roster = roster_fixture()
        roster = [member for member in roster
                  if member.job_code != StaffJobName.COOK]
        result = analyze_staff_roster(roster)

        self.assertEqual(
            {gap.meal_code.value for gap in result.cook_window_gaps},
            {"breakfast", "lunch", "dinner"},
        )

    def test_removing_overnight_cook_exposes_dinner_cook_gap(self):
        roster = [member for member in roster_fixture()
                  if member.code != "cook-night"]

        result = analyze_staff_roster(roster)

        dinner_gaps = [gap for gap in result.cook_window_gaps
                       if gap.meal_code.value == "dinner"]
        self.assertEqual(
            [(gap.start_seconds // HOUR, gap.end_seconds // HOUR)
             for gap in dinner_gaps],
            [(18, 20)],
        )

    def test_wrong_job_schedule_pair_is_structurally_rejected(self):
        roster = roster_fixture()
        person = next(member for member in roster if member.code == "security-day")
        person.schedule_code = StaffScheduleName.R_DAY_FIRSTAID

        result = analyze_staff_roster(roster)

        self.assertTrue(any(error.code == "job_schedule_mismatch"
                            and error.person_code == "security-day"
                            for error in result.structural_errors))

    def test_reused_schedule_template_is_valid_for_multiple_people(self):
        roster = roster_fixture(extra_staff=1)

        result = analyze_staff_roster(roster)

        self.assertFalse(any(error.code == "duplicate_person_code"
                             for error in result.structural_errors))
        self.assertFalse(any(error.code == "unknown_schedule_code"
                             for error in result.structural_errors))

    def test_duplicate_person_code_is_rejected(self):
        roster = roster_fixture()
        roster.append(roster[1].model_copy())

        result = analyze_staff_roster(roster)

        self.assertTrue(any(error.code == "duplicate_person_code"
                            for error in result.structural_errors))
        self.assertEqual((result.staff_count, result.guest_count, result.total_count),
                         (26, 104, 130))

    def test_duplicate_identity_cannot_fill_a_missing_family_cohort(self):
        roster = roster_fixture()
        security_swing = next(member for member in roster
                              if member.code == "security-swing")
        security_swing.schedule_code = StaffScheduleName.R_DAY_SECURITY
        roster.append(StaffRosterEntry(
            code="security-swing",
            job_code=StaffJobName.SECURITY_OFFICER,
            schedule_code=StaffScheduleName.R_SWING_SECURITY,
            supervisor_code="manager",
        ))

        result = analyze_staff_roster(roster)

        self.assertTrue(any(error.code == "duplicate_person_code"
                            for error in result.structural_errors))
        security_gaps = [gap for gap in result.family_gaps
                         if gap.family_code.value == "security"]
        self.assertEqual(
            [(gap.start_seconds // HOUR, gap.end_seconds // HOUR)
             for gap in security_gaps],
            [(15, 16), (18, 20)],
        )

    def test_roster_preflight_url_is_reachable(self):
        self.assertIs(resolve("/api/staff-roster/validate/").func,
                      validate_staff_roster)

    def test_cook_coverage_uses_effective_shifted_meal_window(self):
        roster = [member for member in roster_fixture()
                  if member.code != "cook-night"]
        schedule = {
            "meal_windows": {
                "dinner": {"start_seconds": 20 * HOUR, "end_seconds": 22 * HOUR},
            },
            "staff_breaks": {
                "overnight_cook_early": {
                    "start_seconds": 22 * HOUR, "end_seconds": 23 * HOUR,
                },
                "overnight_cook_late": {
                    "start_seconds": 23 * HOUR, "end_seconds": 24 * HOUR,
                },
            },
        }

        result = analyze_staff_roster(roster, schedule)

        dinner_gaps = [gap for gap in result.cook_window_gaps
                       if gap.meal_code.value == "dinner"]
        self.assertEqual(
            [(gap.start_seconds // HOUR, gap.end_seconds // HOUR)
             for gap in dinner_gaps],
            [(20, 22)],
        )

    def test_validation_endpoint_accepts_125_person_preflight_without_creating_run(self):
        body = {
            "staff_roster": [member.model_dump(mode="json")
                             for member in roster_fixture()],
        }
        request = RequestFactory().post(
            "/api/staff-roster/validate/",
            data=json.dumps(body),
            content_type="application/json",
        )

        with patch("world.runs.views.create_run") as create_run:
            response = validate_staff_roster(request)
            create_run.assert_not_called()
        payload = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertEqual((payload["staff_count"], payload["guest_count"],
                          payload["total_count"]), (25, 100, 125))
        self.assertEqual(payload["current_run_person_limit"], 112)
        self.assertFalse(payload["within_current_run_person_limit"])
        self.assertTrue(payload["structural_valid"])
        self.assertTrue(payload["family_post_coverage_complete"])
        self.assertTrue(payload["cook_meal_coverage_complete"])
        self.assertTrue(payload["ratio_run_creation_supported"])
        self.assertEqual(payload["resolved_staff_room_count"], 9)
        self.assertIn("does not establish duty completion",
                      payload["coverage_scope"])

    def test_validation_endpoint_reports_staff_room_field_overflow_as_unsupported(self):
        body = {
            "staff_roster": [member.model_dump(mode="json")
                             for member in roster_fixture()],
            "staff_room_count": 32768,
        }
        request = RequestFactory().post(
            "/api/staff-roster/validate/",
            data=json.dumps(body),
            content_type="application/json",
        )

        response = validate_staff_roster(request)
        payload = json.loads(response.content)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(payload["ratio_run_creation_supported"])
        self.assertEqual(payload["resolved_staff_room_count"], 32768)
        self.assertIn("existing stored field limit", payload["ratio_run_creation_reason"])

    def test_validation_endpoint_rejects_unknown_fields_and_codes(self):
        body = {
            "staff_roster": [{
                "code": "manager",
                "job_code": "not-a-job",
                "schedule_code": "not-a-schedule",
                "supervisor_code": None,
                "surprise": True,
            }],
        }
        request = RequestFactory().post(
            "/api/staff-roster/validate/",
            data=json.dumps(body),
            content_type="application/json",
        )

        response = validate_staff_roster(request)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(json.loads(response.content)["error"], "invalid_request")

    def test_codex_exposes_typed_roster_catalogs_and_family_crosswalk(self):
        payload = json.loads(codex(RequestFactory().get("/api/codex/")).content)

        self.assertIn("first_aid_attendant", payload["staff_jobs"])
        self.assertIn("restaurant_bar_attendant", payload["staff_jobs"])
        self.assertIn("maintenance_technician", payload["staff_jobs"])
        self.assertEqual(
            payload["staff_job_families"]["head_chef"], "kitchen",
        )
        self.assertEqual(payload["staff_job_families"]["cook"], "kitchen")
        self.assertIn("r_overnight_cook", payload["staff_schedules"])
        self.assertIn("r_overnight_head_chef", payload["staff_schedules"])
        self.assertIn("coverage_overnight", payload["staff_shifts"])

    def test_analysis_request_requires_at_least_one_roster_entry(self):
        with self.assertRaises(ValueError):
            StaffRosterValidationRequest.model_validate({"staff_roster": []})

    def test_run_schedule_rejects_catalogued_cook_break_overlapping_dinner(self):
        with self.assertRaisesRegex(ValueError, "cook break cannot overlap"):
            resolve_run_schedule({
                "staff_breaks": {
                    "r_swing_cook": {
                        "start_seconds": 18 * HOUR,
                        "end_seconds": 19 * HOUR,
                    },
                },
            })

    def test_validation_endpoint_rejects_invalid_effective_schedule(self):
        body = {
            "staff_roster": [member.model_dump(mode="json")
                             for member in roster_fixture()],
            "schedule": {
                "staff_breaks": {
                    "r_swing_cook": {
                        "start_seconds": 18 * HOUR,
                        "end_seconds": 19 * HOUR,
                    },
                },
            },
        }
        request = RequestFactory().post(
            "/api/staff-roster/validate/",
            data=json.dumps(body),
            content_type="application/json",
        )

        response = validate_staff_roster(request)

        self.assertEqual(response.status_code, 400)
        self.assertIn("a cook break cannot overlap a meal-service window",
                      json.loads(response.content)["message"])
