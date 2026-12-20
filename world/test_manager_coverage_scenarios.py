import json

from django.test import RequestFactory, SimpleTestCase, TestCase
from unittest.mock import patch
from django.urls import reverse

from world.codex import (IntentionName, StaffDutyStateName, StaffScheduleName,
                         STAFF_JOB_DEFINITIONS, STAFF_SCHEDULE_DEFINITIONS,
                         StaffJobName, StaffScheduleEventName, next_staff_shift_start,
                         staff_duty_context)
from world.models import Location, Person, Run, WorldEvent
from world.scenario import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                            create_storm_hotel_run)
from world.rules import build_options
from world.codex import DecisionOption, PersonState
from world.engine import advance_to_next_boundary
from world.services import _snapshot
from world.test_runtime_fixtures import freeze_decisions_with_owner
from world.scenarios.views import scenario_configuration


class ManagementCoverageScheduleTests(SimpleTestCase):
    def test_control_and_experimental_manager_deputy_shift_boundaries(self):
        cases = (
            (StaffScheduleName.DAY_MANAGER, 6, 18),
            (StaffScheduleName.OVERNIGHT_DEPUTY, 18, 6),
            (StaffScheduleName.COVERAGE_LATE_MANAGER, 8, 20),
            (StaffScheduleName.COVERAGE_LATE_DEPUTY, 20, 8),
        )
        for schedule, start_hour, end_hour in cases:
            with self.subTest(schedule=schedule):
                start = start_hour * 3_600
                end = end_hour * 3_600
                self.assertEqual(staff_duty_context(schedule, start - 1)[1],
                                 StaffDutyStateName.OFF_SHIFT)
                self.assertEqual(staff_duty_context(schedule, start)[1],
                                 StaffDutyStateName.ON_SHIFT)
                self.assertEqual(staff_duty_context(schedule, end - 1)[1],
                                 StaffDutyStateName.ON_SHIFT)
                self.assertEqual(staff_duty_context(schedule, end)[1],
                                 StaffDutyStateName.OFF_SHIFT)

        self.assertEqual(next_staff_shift_start(
            StaffScheduleName.COVERAGE_LATE_MANAGER, 20 * 3_600), 32 * 3_600)
        self.assertEqual(next_staff_shift_start(
            StaffScheduleName.COVERAGE_LATE_DEPUTY, 8 * 3_600), 20 * 3_600)

    def test_each_rota_has_only_the_two_declared_scheduled_unavailability_hours(self):
        rosters = (
            (StaffScheduleName.DAY_MANAGER, StaffScheduleName.OVERNIGHT_DEPUTY),
            (StaffScheduleName.COVERAGE_LATE_MANAGER, StaffScheduleName.COVERAGE_LATE_DEPUTY),
        )
        for manager, deputy in rosters:
            unavailable_hours = []
            for hour in range(24):
                instant = hour * 3_600 + 1_800
                states = (staff_duty_context(manager, instant)[1],
                          staff_duty_context(deputy, instant)[1])
                on_shift = [state == StaffDutyStateName.ON_SHIFT for state in states]
                if not any(on_shift):
                    unavailable_hours.append(hour)
            with self.subTest(manager=manager, deputy=deputy):
                self.assertEqual(unavailable_hours, [1, 13])

    def test_break_intervals_are_identical_for_control_and_experimental_roles(self):
        manager_control, manager_control_state, _ = staff_duty_context(
            StaffScheduleName.DAY_MANAGER, 13 * 3_600)
        manager_variant, manager_variant_state, _ = staff_duty_context(
            StaffScheduleName.COVERAGE_LATE_MANAGER, 13 * 3_600)
        deputy_control, deputy_control_state, _ = staff_duty_context(
            StaffScheduleName.OVERNIGHT_DEPUTY, 1 * 3_600)
        deputy_variant, deputy_variant_state, _ = staff_duty_context(
            StaffScheduleName.COVERAGE_LATE_DEPUTY, 1 * 3_600)
        self.assertEqual((manager_control.break_start_seconds, manager_control.break_end_seconds),
                         (manager_variant.break_start_seconds, manager_variant.break_end_seconds))
        self.assertEqual((deputy_control.break_start_seconds, deputy_control.break_end_seconds),
                         (deputy_variant.break_start_seconds, deputy_variant.break_end_seconds))
        self.assertEqual(manager_control_state, StaffDutyStateName.BREAK_AVAILABLE)
        self.assertEqual(manager_variant_state, StaffDutyStateName.BREAK_AVAILABLE)
        self.assertEqual(deputy_control_state, StaffDutyStateName.BREAK_AVAILABLE)
        self.assertEqual(deputy_variant_state, StaffDutyStateName.BREAK_AVAILABLE)
        for schedule, break_start, break_end in (
            (StaffScheduleName.DAY_MANAGER, 13, 14),
            (StaffScheduleName.COVERAGE_LATE_MANAGER, 13, 14),
            (StaffScheduleName.OVERNIGHT_DEPUTY, 1, 2),
            (StaffScheduleName.COVERAGE_LATE_DEPUTY, 1, 2),
        ):
            with self.subTest(schedule=schedule):
                self.assertEqual(staff_duty_context(schedule, break_start * 3_600 - 1)[1],
                                 StaffDutyStateName.ON_SHIFT)
                self.assertEqual(staff_duty_context(schedule, break_start * 3_600)[1],
                                 StaffDutyStateName.BREAK_AVAILABLE)
                self.assertEqual(staff_duty_context(schedule, break_end * 3_600 - 1)[1],
                                 StaffDutyStateName.BREAK_AVAILABLE)
                self.assertEqual(staff_duty_context(schedule, break_end * 3_600)[1],
                                 StaffDutyStateName.ON_SHIFT)

    def test_manager_and_deputy_sleep_options_fit_their_variant_next_shift(self):
        locations = [{"id": "staff-bedroom", "name": "Staff bedroom",
                      "activities": ["sleep"], "setting": "private",
                      "access_roles": ["staff"], "sleeping_capacity": 1}]
        cases = (
            (StaffScheduleName.COVERAGE_LATE_MANAGER, 21 * 3_600, 32 * 3_600),
            (StaffScheduleName.COVERAGE_LATE_DEPUTY, 9 * 3_600, 20 * 3_600),
        )
        for schedule, now, next_start in cases:
            with self.subTest(schedule=schedule):
                definition = STAFF_SCHEDULE_DEFINITIONS[schedule]
                person = PersonState(
                    id="staff-manager-deputy", name="Staff member", role="staff",
                    age=40, gender="female", location_id="staff-bedroom",
                    known_location_codes=["staff-bedroom"], personal_room_code="staff-bedroom",
                    personal_room_allocation_event_sequence=1,
                    needs={"hunger": 0, "thirst": 0, "fatigue": 0.8,
                           "recreation": 0, "danger": 0},
                    traits={"composure": 0.5, "risk_tolerance": 0.5,
                            "social_preference": 0.5},
                    staff_profile={"job_code": definition.job_code.value,
                                   "title": STAFF_JOB_DEFINITIONS[definition.job_code].title,
                                   "department": STAFF_JOB_DEFINITIONS[definition.job_code].department.value,
                                   "reports_to": (None if definition.job_code == StaffJobName.HOTEL_MANAGER
                                                  else {"id": "staff-manager", "name": "Hotel Manager",
                                                        "job_code": StaffJobName.HOTEL_MANAGER.value}),
                                   "schedule_code": schedule.value,
                                   "shift_code": definition.shift.value,
                                   "duty_state": StaffDutyStateName.OFF_SHIFT,
                                   "remaining_shift_seconds": 0},
                )
                with patch("world.rules.activity_duration_seconds", return_value=9 * 3_600):
                    sleep = next(
                        option for option in build_options(
                            person, locations, simulation_time=now,
                            reachable_location_codes={"staff-bedroom"})
                        if isinstance(option, DecisionOption) and option.activity_code == "sleep"
                    )
                self.assertLess(now + sleep.estimated_duration_seconds, next_start)
                self.assertIn(f"{next_start}", sleep.reason)


class ManagementCoverageScenarioCreationTests(TestCase):
    def test_ordinary_100_person_scenario_keeps_89_guests_and_original_staffing(self):
        run = create_storm_hotel_run(person_count=100, seed=7310, provider="scripted")

        self.assertEqual(run.scenario, "storm_hotel")
        self.assertEqual(run.people.filter(role=Person.Role.GUEST).count(), 89)
        self.assertEqual(run.people.filter(role=Person.Role.STAFF).count(), 11)
        manager = run.people.get(code="staff-manager")
        self.assertEqual(manager.job_code, "hotel_manager")
        self.assertEqual(manager.staff_schedule_code, StaffScheduleName.DAY_MANAGER.value)
        self.assertFalse(run.people.filter(job_code="deputy_manager").exists())

    def test_control_and_experimental_scenarios_preserve_same_100_guest_roster(self):
        control = create_storm_hotel_run(
            person_count=112, seed=7311, provider="scripted",
            scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO)
        experimental = create_storm_hotel_run(
            person_count=112, seed=7311, provider="scripted",
            scenario=MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO)

        self.assertEqual(control.people.filter(role=Person.Role.GUEST).count(), 100)
        self.assertEqual(experimental.people.filter(role=Person.Role.GUEST).count(), 100)
        self.assertEqual(control.people.filter(role=Person.Role.STAFF).count(), 12)
        self.assertEqual(experimental.people.filter(role=Person.Role.STAFF).count(), 12)

        control_rooms = dict(control.locations.filter(sleeping_capacity__isnull=False)
                             .values_list("party_code", "code"))
        experimental_rooms = dict(experimental.locations.filter(sleeping_capacity__isnull=False)
                                  .values_list("party_code", "code"))
        self.assertEqual(control_rooms, experimental_rooms)
        control_guests = {
            person.code: (person.party_code, person.name, person.age, person.gender,
                          person.traits, person.known_location_codes)
            for person in control.people.filter(role=Person.Role.GUEST)
        }
        experimental_guests = {
            person.code: (person.party_code, person.name, person.age, person.gender,
                          person.traits, person.known_location_codes)
            for person in experimental.people.filter(role=Person.Role.GUEST)
        }
        self.assertEqual(control_guests, experimental_guests)

        control_staff = {person.code: (person.job_code,
                                       person.supervisor.code if person.supervisor else None,
                                       person.staff_schedule_code,
                                       person.name, person.age, person.gender, person.traits)
                         for person in control.people.filter(role=Person.Role.STAFF)
                         .select_related("supervisor")}
        experimental_staff = {person.code: (person.job_code,
                                            person.supervisor.code if person.supervisor else None,
                                            person.staff_schedule_code,
                                            person.name, person.age, person.gender, person.traits)
                              for person in experimental.people.filter(role=Person.Role.STAFF)
                              .select_related("supervisor")}
        self.assertEqual(set(control_staff), set(experimental_staff))
        self.assertEqual(control_staff["staff-deputy-manager"][:2],
                         experimental_staff["staff-deputy-manager"][:2])
        self.assertEqual(control_staff["staff-manager"][0:2],
                         experimental_staff["staff-manager"][0:2])
        self.assertEqual(control_staff["staff-manager"][2], StaffScheduleName.DAY_MANAGER.value)
        self.assertEqual(experimental_staff["staff-manager"][2],
                         StaffScheduleName.COVERAGE_LATE_MANAGER.value)
        self.assertEqual(control_staff["staff-deputy-manager"][2],
                         StaffScheduleName.OVERNIGHT_DEPUTY.value)
        self.assertEqual(experimental_staff["staff-deputy-manager"][2],
                         StaffScheduleName.COVERAGE_LATE_DEPUTY.value)
        self.assertEqual(
            {code: details[3:] for code, details in control_staff.items()},
            {code: details[3:] for code, details in experimental_staff.items()},
        )
        for code in set(control_staff) - {"staff-manager", "staff-deputy-manager"}:
            self.assertEqual(control_staff[code][2], experimental_staff[code][2])

        control_handoff_events = list(WorldEvent.objects.filter(
            run=control, simulation_time=18 * 3_600,
        ).order_by("sequence").values("sequence", "kind", "actors"))
        manager_ends = [event for event in control_handoff_events
                        if event["kind"] == StaffScheduleEventName.SHIFT_ENDED.value
                        and "staff-manager" in event["actors"]]
        deputy_starts = [event for event in control_handoff_events
                         if event["kind"] == StaffScheduleEventName.SHIFT_STARTED.value
                         and "staff-deputy-manager" in event["actors"]]
        self.assertEqual(len(manager_ends), 1)
        self.assertEqual(len(deputy_starts), 1)
        self.assertLess(manager_ends[0]["sequence"], deputy_starts[0]["sequence"])

        same_time_events = list(WorldEvent.objects.filter(
            run=experimental, simulation_time=8 * 3_600,
        ).order_by("sequence").values("sequence", "kind", "actors"))
        deputy_ends = [event for event in same_time_events
                       if event["kind"] == StaffScheduleEventName.SHIFT_ENDED.value
                       and "staff-deputy-manager" in event["actors"]]
        manager_starts = [event for event in same_time_events
                          if event["kind"] == StaffScheduleEventName.SHIFT_STARTED.value
                          and "staff-manager" in event["actors"]]
        self.assertEqual(len(deputy_ends), 1)
        self.assertEqual(len(manager_starts), 1)
        self.assertLess(deputy_ends[0]["sequence"], manager_starts[0]["sequence"])

        live_state = _snapshot(experimental)
        live_events = []
        for _ in range(1_000):
            if live_state["simulation_time"] >= 20 * 3_600:
                break
            live_state = advance_to_next_boundary(live_state)
            live_events.extend(live_state["events"])
        self.assertEqual(live_state["simulation_time"], 20 * 3_600)
        at_twenty = [event for event in live_events if event["time"] == 20 * 3_600]
        manager_ends = [event for event in at_twenty
                        if event["kind"] == StaffScheduleEventName.SHIFT_ENDED.value
                        and event["person_id"] == "staff-manager"]
        deputy_starts = [event for event in at_twenty
                         if event["kind"] == StaffScheduleEventName.SHIFT_STARTED.value
                         and event["person_id"] == "staff-deputy-manager"]
        self.assertEqual(len(manager_ends), 1)
        self.assertEqual(len(deputy_starts), 1)
        self.assertLess(at_twenty.index(manager_ends[0]), at_twenty.index(deputy_starts[0]))

        deputy_detail = self.client.get(reverse(
            "people:detail", args=[control.pk, "staff-deputy-manager"],
        ))
        self.assertEqual(deputy_detail.status_code, 200)
        deputy_profile = deputy_detail.json()["staff_profile"]
        self.assertEqual(deputy_profile["job_code"], "deputy_manager")
        self.assertEqual(deputy_profile["title"], "Deputy Manager")
        self.assertEqual(deputy_profile["department"], "management")
        self.assertEqual(deputy_profile["reports_to"]["id"], "staff-manager")
        self.assertEqual(deputy_profile["reports_to"]["job_code"], "hotel_manager")
        self.assertEqual(
            deputy_profile["reports_to"]["name"],
            control.people.get(code="staff-manager").name,
        )
        for private_field in (
            "direct_reports", "location", "health", "needs", "is_asleep",
            "activity_id", "known_location_codes", "known_understanding",
        ):
            self.assertNotIn(private_field, deputy_profile)

    def test_coverage_variants_reject_any_population_other_than_112_before_creation(self):
        for scenario in (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                         MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO):
            for person_count, message in (
                (100, "require exactly 112 people"),
                (111, "require exactly 112 people"),
                (113, "between 12 and 112"),
            ):
                with self.subTest(scenario=scenario, person_count=person_count):
                    with self.assertRaisesRegex(ValueError, message):
                        create_storm_hotel_run(person_count=person_count, seed=7312,
                                               scenario=scenario, provider="scripted")


class ReceptionObstructionScenarioCatalogTests(SimpleTestCase):
    def test_reception_locked_door_scenario_is_listed_as_an_experiment(self):
        response = scenario_configuration(RequestFactory().get(
            "/api/scenario-configuration/?audience=tooling"))

        self.assertEqual(response.status_code, 200)
        scenarios = {item["code"]: item for item in json.loads(response.content)["scenarios"]}
        self.assertIn("injected_locked_reception_door", scenarios)
        scenario = scenarios["injected_locked_reception_door"]
        self.assertFalse(scenario["default"])
        self.assertTrue(scenario["experimental"])


class ManagementCoverageApiTests(TestCase):
    def test_scenario_configuration_declares_fixed_population_and_shift_arm(self):
        response = self.client.get(reverse("scenarios:configuration"), {"audience": "tooling"})

        self.assertEqual(response.status_code, 200)
        scenarios = {item["code"]: item for item in response.json()["scenarios"]}
        ordinary = scenarios["storm_hotel"]
        self.assertTrue(ordinary["default"])
        self.assertIsNone(ordinary["person_count"])
        self.assertEqual(ordinary["staff_count"], 11)
        self.assertEqual(scenarios[MANAGEMENT_COVERAGE_CONTROL_SCENARIO]["person_count"], 112)
        self.assertEqual(scenarios[MANAGEMENT_COVERAGE_CONTROL_SCENARIO]["guest_count"], 100)
        self.assertEqual(scenarios[MANAGEMENT_COVERAGE_CONTROL_SCENARIO]["staff_count"], 12)
        self.assertTrue(scenarios[MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO]["experimental"])
        self.assertIn("technical support ceiling", response.json()["population_guidance"])
        self.assertIn("not a product population maximum", response.json()["population_guidance"])

    def test_run_creation_selects_coverage_scenario_only_at_112_people(self):
        for scenario in (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                         MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO):
            response = self.client.post(
                reverse("runs:list"),
                data=json.dumps({"provider": "scripted", "scenario": scenario,
                                 "person_count": 112, "seed": 7313}),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 201, response.json())
            self.assertEqual(response.json()["scenario"], scenario)
            self.assertEqual(response.json()["counts"]["people"], 112)

        for scenario in (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                         MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO):
            response = self.client.post(
                reverse("runs:list"),
                data=json.dumps({"provider": "scripted", "scenario": scenario,
                                 "person_count": 111, "seed": 7314}),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertIn("require exactly 112 people", response.json()["message"])

    def test_six_staff_rooms_are_opt_in_and_persisted_per_run(self):
        base = {"provider": "scripted", "scenario": MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                "person_count": 112, "seed": 7315}
        ordinary = self.client.post(
            reverse("runs:list"), data=json.dumps(base), content_type="application/json",
        )
        self.assertEqual(ordinary.status_code, 201, ordinary.json())
        self.assertEqual(ordinary.json()["staff_room_count"], 0)
        self.assertEqual(ordinary.json()["staff_rooms_per_staff"], 0)
        ordinary_run = Run.objects.get(pk=ordinary.json()["id"])
        self.assertFalse(Location.objects.filter(run=ordinary_run, designated_staff_bedroom=True).exists())

        opted_in = self.client.post(
            reverse("runs:list"),
            data=json.dumps({**base, "seed": 7316, "staff_room_count": 6}),
            content_type="application/json",
        )
        self.assertEqual(opted_in.status_code, 201, opted_in.json())
        payload = opted_in.json()
        self.assertEqual(payload["staff_room_count"], 6)
        self.assertEqual(payload["staff_rooms_per_staff"], 0.5)
        opted_in_run = Run.objects.get(pk=payload["id"])
        designated = Location.objects.filter(run=opted_in_run, designated_staff_bedroom=True)
        self.assertEqual(designated.count(), 6)
        self.assertEqual(set(designated.values_list("sleeping_capacity", flat=True)), {2})

        invalid_values = [
            {**base, "seed": 7317, "staff_room_count": True},
            {**base, "seed": 7318, "staff_room_count": 1},
            {**base, "seed": 7319, "staff_room_count": 7},
            {**base, "scenario": "storm_hotel", "seed": 7320, "staff_room_count": 6},
        ]
        for payload in invalid_values:
            with self.subTest(staff_room_count=payload["staff_room_count"], scenario=payload["scenario"]):
                invalid = self.client.post(
                    reverse("runs:list"), data=json.dumps(payload), content_type="application/json",
                )
                self.assertEqual(invalid.status_code, 400, invalid.json())

    def test_opted_in_staff_packet_explains_unanimous_sharing_without_revealing_a_room(self):
        response = self.client.post(
            reverse("runs:list"),
            data=json.dumps({"provider": "scripted", "scenario": MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                             "person_count": 112, "seed": 7318, "staff_room_count": 6}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        run = Run.objects.get(pk=response.json()["id"])
        run.simulation_time = 20 * 3_600
        run.save(update_fields=["simulation_time"])
        manager = run.people.get(job_code=StaffJobName.HOTEL_MANAGER.value)
        manager.location = run.locations.get(code="reception")
        manager.known_location_codes = ["reception"]
        manager.fatigue = 0.8
        manager.intention = IntentionName.ARRANGE_STAFF_ACCOMMODATION.value
        manager.save(update_fields=["location", "known_location_codes", "fatigue", "intention"])
        run.boundaries.filter(status="frozen").update(status="stale")

        boundary = freeze_decisions_with_owner(
            run, person_codes=[manager.code], decision_phase_enabled=True,
        )
        manager_decision = boundary.decisions.get(person=manager)

        self.assertIsNotNone(boundary)
        packet = manager_decision.packet
        option = next(item for item in packet["options"]
                      if item["kind"] == "staff_accommodation_request")
        self.assertIn("each current holder", option["reason"])
        self.assertIn("unanimous consent", option["reason"])
        self.assertIn("each holder can release only their own grant", option["reason"])
        self.assertNotIn("room_code", option)
        self.assertNotIn("holder_id", option)
        self.assertNotIn("sleeping_entitlements", option)
