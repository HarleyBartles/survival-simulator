import copy

from django.test import SimpleTestCase
from pydantic import ValidationError

from world.codex import (ActivityName, ActivityInterruptionContext, ActivityStageName,
                         ActivityStatusName, ActivityWaitReasonName,
                         DecisionOption, MealSeatWaitContext, MealSeatWaitOption,
                         PreServiceMealWaitOption,
                         DecisionPhaseName, IntentionChoiceOption, IntentionName, NoticeReadOption,
                         NoticeReadReasonName,
                         MealSeatWaitPolicy, MealWindowName, PressureDeferralOption, PersonState,
                         RoomVisitAccessActionName,
                         RoomVisitAccessOption, RoomVisitResponseActionName,
                         RoomVisitResponseOption, StaffJobName, StaffScheduleDefinition,
                         StaffScheduleName, StaffShiftDefinition, StaffShiftName,
                         StaffDutyStateName, staff_duty_context, staff_work_fits_shift,
                         StaffWorkName, StaffWorkActionName, StaffWorkOption, StaffWorkCommitmentName,
                         STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS, CODEX, StaffAccommodationRequestOption,
                         RestaurantEntranceSignReadOption, pressure_deferral_review_interval)
from world.codex import meal_seat_wait_seconds
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceRecord, EvidenceSubjectKind
from world.rules import (build_options as evaluate_options, build_packet as freeze_packet,
                         activity_duration_seconds, project_knowledge, project_understanding,
                         _scheduled_work_overlap_seconds,
                         _staff_break_interval_for_shift)


def build_options(person, locations, reachable_location_codes=None, **kwargs):
    """Treat unqualified test fixtures as connected; route tests specify the set explicitly."""
    reachable = ({location["id"] for location in locations}
                 if reachable_location_codes is None else reachable_location_codes)
    return evaluate_options(person, locations, reachable_location_codes=reachable, **kwargs)


def build_packet(request_id, simulation_time, person, locations, evidence, current_evidence=None):
    return freeze_packet(
        request_id, simulation_time, person, locations, evidence,
        reachable_location_codes={location["id"] for location in locations},
        current_evidence=current_evidence,
    )


def work_packet(request_id, simulation_time, person, locations, staff_tasks,
                reachable_location_codes=None):
    reachable = ({location["id"] for location in locations}
                 if reachable_location_codes is None else reachable_location_codes)
    return freeze_packet(
        request_id, simulation_time, person, locations, [],
        reachable_location_codes=reachable, staff_tasks=staff_tasks,
    )


class StaffScheduleCatalogTests(SimpleTestCase):
    def test_catalog_defines_two_twelve_hour_shifts_and_typed_break_windows(self):
        day = STAFF_SHIFT_DEFINITIONS[StaffShiftName.DAY]
        overnight = STAFF_SHIFT_DEFINITIONS[StaffShiftName.OVERNIGHT]

        self.assertEqual((day.start_seconds, day.end_seconds), (6 * 3_600, 18 * 3_600))
        self.assertEqual((overnight.start_seconds, overnight.end_seconds), (18 * 3_600, 6 * 3_600))
        self.assertEqual(set(STAFF_SCHEDULE_DEFINITIONS), set(StaffScheduleName))
        for schedule in STAFF_SCHEDULE_DEFINITIONS.values():
            self.assertEqual(schedule.break_end_seconds - schedule.break_start_seconds, 3_600)

    def test_catalog_models_reject_zero_length_shifts_and_non_hour_breaks(self):
        with self.assertRaisesRegex(ValidationError, "nonzero duration"):
            StaffShiftDefinition(
                label="Invalid shift", meaning="Test fixture",
                start_seconds=6 * 3_600, end_seconds=6 * 3_600,
                bootstrap_hotel_arrival_window=(3 * 3_600, 4 * 3_600),
                bootstrap_meal_window=(4 * 3_600, 5 * 3_600),
            )

        with self.assertRaisesRegex(ValidationError, "one hour"):
            StaffScheduleDefinition(
                shift=StaffShiftName.DAY,
                job_code=StaffJobName.COOK,
                break_start_seconds=10 * 3_600,
                break_end_seconds=10 * 3_600 + 30 * 60,
            )

    def test_duty_state_and_remaining_time_follow_day_and_overnight_clock(self):
        day_schedule, day_state, day_remaining = staff_duty_context(
            StaffScheduleName.DAY_COOK_EARLY, 17 * 3_600 + 30 * 60,
        )
        night_schedule, night_state, night_remaining = staff_duty_context(
            StaffScheduleName.OVERNIGHT_RECEPTIONIST, 30 * 60,
        )

        self.assertEqual(day_schedule.shift, StaffShiftName.DAY)
        self.assertEqual((day_state, day_remaining), (StaffDutyStateName.ON_SHIFT, 1_800))
        self.assertEqual(night_schedule.shift, StaffShiftName.OVERNIGHT)
        self.assertEqual((night_state, night_remaining), (StaffDutyStateName.BREAK_AVAILABLE, 19_800))

    def test_new_work_must_finish_by_shift_end_including_shortest_travel(self):
        schedule = StaffScheduleName.DAY_COOK_EARLY
        boundary = 17 * 3_600 + 30 * 60

        self.assertTrue(staff_work_fits_shift(schedule, boundary, 0, 1_800))
        self.assertFalse(staff_work_fits_shift(schedule, boundary, 1, 1_800))
        self.assertFalse(staff_work_fits_shift(schedule, 18 * 3_600, 0, 1))


class StaffBreakOptionEligibilityTests(SimpleTestCase):
    def _cook(self, duty_state, fatigue=0.8, recreation=0.8):
        return PersonState(
            id="staff-cook-1", name="Casey Cook", role="staff", age=30, gender="female",
            location_id="staff-room", known_location_codes=["staff-room", "kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": fatigue,
                   "recreation": recreation, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "social_preference": 0.5},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Chef", "job_code": "head_chef"},
                           "schedule_code": "day_cook_early", "shift_code": "day",
                           "duty_state": duty_state, "remaining_shift_seconds": 3_600},
        )

    def _staff_room(self):
        return [{"id": "staff-room", "name": "Staff room", "activities": ["rest", "read", "watch_tv"],
                 "access_roles": ["staff"], "setting": "staff_only"}]

    def test_on_shift_staff_room_leisure_is_suppressed_until_break_opens(self):
        options = build_options(self._cook(StaffDutyStateName.ON_SHIFT), self._staff_room())

        self.assertFalse(any(isinstance(option, DecisionOption) for option in options))

    def test_break_only_exposes_pressure_backed_staff_room_activities(self):
        high = build_options(self._cook(StaffDutyStateName.BREAK_AVAILABLE), self._staff_room())
        low = build_options(self._cook(StaffDutyStateName.BREAK_AVAILABLE, fatigue=0.1, recreation=0.1),
                            self._staff_room())
        off_shift = build_options(self._cook(StaffDutyStateName.OFF_SHIFT), self._staff_room())

        self.assertTrue({option.activity_code for option in high if isinstance(option, DecisionOption)}
                        .issuperset({"rest", "read", "watch_tv"}))
        self.assertFalse(any(isinstance(option, DecisionOption) for option in low))
        self.assertTrue(any(isinstance(option, DecisionOption) and option.activity_code == "rest"
                            for option in off_shift))

    def test_task_options_are_removed_when_route_and_service_do_not_fit_shift(self):
        person = self._cook(StaffDutyStateName.ON_SHIFT, fatigue=0.1, recreation=0.1)
        task = {"code": "kitchen_preparation:001", "template_code": "kitchen_preparation",
                "status": "available", "target_location_id": "kitchen", "owner_person_id": None,
                "travel_seconds": 1, "service_seconds": 1_800}
        locations = [*self._staff_room(), {"id": "kitchen", "name": "Kitchen", "activities": [],
                                          "access_roles": ["staff"], "setting": "staff_only"}]

        options = evaluate_options(person, locations, reachable_location_codes={"staff-room", "kitchen"},
                                   simulation_time=17 * 3_600 + 30 * 60, staff_tasks=[task])

        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in options))


class MealWindowEligibilityTests(SimpleTestCase):
    def test_schedule_wait_lead_boundaries_are_independent_of_patience_and_route_eta(self):
        opening = 12 * 3_600
        restaurant = [{"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
                       "access_roles": ["guest"], "setting": "dining"}]
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
                            "location_id": "room-a", "known_location_codes": ["room-a", "restaurant"],
                        })

        for lead in (900, 1_800, 3_600):
            for patience in (0.0, 0.5, 1.0):
                with self.subTest(lead=lead, patience=patience):
                    owner = person.model_copy(update={
                        "traits": {**person.traits, "patience": patience},
                    })
                    inside = build_options(
                        owner, restaurant, simulation_time=opening - lead,
                        pre_service_meal_wait_lead_seconds=lead,
                        route_duration_estimates={"restaurant": 37},
                    )
                    at_boundary = [option for option in inside
                                   if isinstance(option, PreServiceMealWaitOption)]
                    self.assertEqual(len(at_boundary), 1)
                    self.assertEqual(at_boundary[0].opening_at, opening)
                    self.assertEqual(at_boundary[0].route_duration_estimate_seconds, 37)

                    outside = build_options(
                        owner, restaurant, simulation_time=opening - lead - 1,
                        pre_service_meal_wait_lead_seconds=lead,
                        route_duration_estimates={"restaurant": 37},
                    )
                    self.assertFalse(any(isinstance(option, PreServiceMealWaitOption)
                                         for option in outside))

        short_route = build_options(
            person, restaurant, simulation_time=opening - 900,
            pre_service_meal_wait_lead_seconds=900,
            route_duration_estimates={"restaurant": 8},
        )
        long_route = build_options(
            person, restaurant, simulation_time=opening - 900,
            pre_service_meal_wait_lead_seconds=900,
            route_duration_estimates={"restaurant": 800},
        )
        short_wait, = [option for option in short_route
                       if isinstance(option, PreServiceMealWaitOption)]
        long_wait, = [option for option in long_route
                      if isinstance(option, PreServiceMealWaitOption)]
        self.assertEqual(short_wait.id, long_wait.id)
        self.assertEqual((short_wait.route_duration_estimate_seconds,
                          long_wait.route_duration_estimate_seconds), (8, 800))

    def test_meal_wait_requires_enabled_lead_known_reachable_restaurant_and_closed_window(self):
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
                            "location_id": "room-a", "known_location_codes": ["room-a", "restaurant"],
                        })
        restaurant = [{"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
                       "access_roles": ["guest"], "setting": "dining"}]
        common = {"simulation_time": 11 * 3_600 + 45 * 60,
                  "route_duration_estimates": {"restaurant": 20}}

        for kwargs in (
                {"pre_service_meal_wait_lead_seconds": 0},
                {"pre_service_meal_wait_lead_seconds": 900,
                 "reachable_location_codes": {"room-a"}},
                {"pre_service_meal_wait_lead_seconds": 900,
                 "route_duration_estimates": {}},
        ):
            options = build_options(person, restaurant, **(common | kwargs))
            self.assertFalse(any(isinstance(option, PreServiceMealWaitOption) for option in options))

        open_options = build_options(
            person, restaurant, simulation_time=12 * 3_600,
            pre_service_meal_wait_lead_seconds=900,
            route_duration_estimates={"restaurant": 20},
        )
        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.activity_code == ActivityName.EAT.value
                            for option in open_options))
        self.assertFalse(any(isinstance(option, PreServiceMealWaitOption)
                             for option in open_options))

    def test_frozen_action_packet_keeps_wait_typed_and_legacy_packet_versions_validate(self):
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
                            "intention": IntentionName.OBTAIN_FOOD,
                            "location_id": "room-a",
                            "known_location_codes": ["room-a", "restaurant"],
                        })
        locations = [
            {"id": "room-a", "name": "Room A", "activities": [],
             "access_roles": ["guest"], "setting": "private"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest"], "setting": "dining"},
        ]
        packet = freeze_packet(
            "pre-service-action", 11 * 3_600 + 45 * 60, person, locations, [],
            reachable_location_codes={"room-a", "restaurant"},
            pre_service_meal_wait_lead_seconds=900,
            route_duration_estimates={"restaurant": 20},
            decision_phase_enabled=True,
        )

        wait, = [option for option in packet.options if isinstance(option, PreServiceMealWaitOption)]
        self.assertEqual(packet.contract_version, 41)
        self.assertEqual(packet.pre_service_meal_wait_lead_seconds, 900)
        self.assertEqual(packet.model_dump(mode="json")["pre_service_meal_wait_lead_seconds"], 900)
        self.assertEqual(wait.route_duration_estimate_seconds, 20)
        self.assertEqual(packet.decision_envelope.active_intention, IntentionName.OBTAIN_FOOD.value)
        self.assertEqual(packet.decision_envelope.candidate_ids, [wait.id])

        ordinary = freeze_packet(
            "legacy-meal-action", 18 * 3_600, person, locations, [],
            reachable_location_codes={"room-a", "restaurant"},
            decision_phase_enabled=True,
        )
        legacy_data = ordinary.model_copy(update={"contract_version": 39}).model_dump(mode="json")
        self.assertNotIn("pre_service_meal_wait_lead_seconds", legacy_data)
        for version in range(36, 41):
            with self.subTest(version=version):
                legacy_data["contract_version"] = version
                if version < 40:
                    legacy_data["decision_envelope"] = None
                else:
                    legacy_data["decision_envelope"] = ordinary.model_dump(mode="json")[
                        "decision_envelope"
                    ]
                validated = type(ordinary).model_validate(copy.deepcopy(legacy_data))
                self.assertEqual(validated.contract_version, version)

    def test_guest_meal_reason_does_not_label_unrelated_choices_as_a_staff_break(self):
        person = guest({"hunger": 0.8, "thirst": 0.8, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
            "location_id": "restaurant",
            "known_location_codes": ["restaurant"],
        })
        restaurant = [{"id": "restaurant", "name": "Restaurant",
                       "activities": ["eat", "drink_water"],
                       "access_roles": ["guest"], "setting": "dining"}]

        options = build_options(person, restaurant, simulation_time=18 * 3_600)
        meal = next(option for option in options
                    if isinstance(option, DecisionOption) and option.activity_code == "eat")
        water = next(option for option in options
                      if isinstance(option, DecisionOption)
                      and option.activity_code == "drink_water")

        self.assertIn("dinner window is open", meal.reason.lower())
        self.assertNotIn("staff break", meal.reason.lower())
        self.assertNotIn("staff break", water.reason.lower())
        self.assertNotIn("window is open", water.reason.lower())

    def test_closed_sign_read_and_restaurant_trip_remain_separate_choices(self):
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
            "location_id": "corridor-f0",
            "known_location_codes": ["corridor-f0", "restaurant"],
        })
        locations = [
            {"id": "corridor-f0", "name": "Ground floor corridor", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]

        options = build_options(
            person, locations, reachable_location_codes={"corridor-f0", "restaurant"},
            simulation_time=19 * 3_600, restaurant_sign_event_sequence=22,
        )

        self.assertTrue(any(isinstance(option, RestaurantEntranceSignReadOption)
                            and option.sign_event_sequence == 22 for option in options))
        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.activity_code == "eat"
                            and option.target_location_id == "restaurant" for option in options))

    def test_closed_sign_does_not_offer_a_trip_without_a_current_route(self):
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
            "location_id": "corridor-f0",
            "known_location_codes": ["corridor-f0", "restaurant"],
        })
        locations = [
            {"id": "corridor-f0", "name": "Ground floor corridor", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]

        options = build_options(
            person, locations, reachable_location_codes={"corridor-f0"},
            simulation_time=19 * 3_600, restaurant_sign_event_sequence=22,
        )

        self.assertTrue(any(isinstance(option, RestaurantEntranceSignReadOption)
                            and option.sign_event_sequence == 22 for option in options))
        self.assertFalse(any(isinstance(option, DecisionOption)
                             and option.activity_code == ActivityName.EAT.value
                             and option.target_location_id == "restaurant" for option in options))

    def test_public_restaurant_sign_can_be_read_by_staff_at_the_entrance(self):
        person = StaffBreakOptionEligibilityTests()._cook(
            StaffDutyStateName.ON_SHIFT,
        ).model_copy(update={
            "location_id": "corridor-f0",
            "known_location_codes": ["corridor-f0", "restaurant"],
            "intention": IntentionName.HANDLE_NOTICE,
        })
        locations = [
            {"id": "corridor-f0", "name": "Ground floor corridor", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]

        options = build_options(
            person, locations, reachable_location_codes={"corridor-f0", "restaurant"},
            simulation_time=17 * 3_600, restaurant_sign_event_sequence=22,
        )

        self.assertTrue(any(isinstance(option, RestaurantEntranceSignReadOption)
                            and option.sign_event_sequence == 22 for option in options))
        packet = freeze_packet(
            "request-staff-sign", 17 * 3_600, person, locations, [],
            reachable_location_codes={"corridor-f0", "restaurant"},
            restaurant_sign_event_sequence=22,
            decision_phase_enabled=True,
        )
        self.assertTrue(any(option.kind == "restaurant_entrance_sign_read"
                            and option.sign_event_sequence == 22 for option in packet.options))

    def test_guest_meal_choice_exists_only_inside_declared_restaurant_windows(self):
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0}).model_copy(update={
            "known_location_codes": ["restaurant"],
        })
        restaurant = [{"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
                       "access_roles": ["guest", "staff"], "setting": "dining"}]

        offered_at = [
            simulation_time for simulation_time in (
                7 * 3_600 - 1, 7 * 3_600, 10 * 3_600 - 1, 10 * 3_600,
                12 * 3_600 - 1, 12 * 3_600, 20 * 3_600 - 1, 20 * 3_600,
            )
            if any(isinstance(option, DecisionOption) and option.activity_code == "eat"
                   for option in build_options(person, restaurant, simulation_time=simulation_time))
        ]

        self.assertEqual(offered_at, [7 * 3_600, 10 * 3_600 - 1,
                                      12 * 3_600, 20 * 3_600 - 1])

    def test_staff_meal_choice_is_only_in_staff_room_during_their_break(self):
        person = StaffBreakOptionEligibilityTests()._cook(
            StaffDutyStateName.BREAK_AVAILABLE, fatigue=0.1, recreation=0.1,
        ).model_copy(update={
            "needs": {"hunger": 0.8, "thirst": 0.1, "fatigue": 0.1,
                      "recreation": 0.1, "danger": 0.0},
            "known_location_codes": ["staff-room", "restaurant"],
        })
        locations = [
            {"id": "staff-room", "name": "Staff room", "activities": ["eat"],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]

        options = build_options(person, locations, simulation_time=10 * 3_600)
        meal_options = [option for option in options
                        if isinstance(option, DecisionOption) and option.activity_code == "eat"]

        self.assertEqual([option.service_location_code for option in meal_options], ["staff-room"])
        self.assertIn("scheduled staff break", meal_options[0].reason.lower())

        packet = build_packet("staff-meal", 10 * 3_600, person, locations, [])
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName.DAY_COOK_EARLY]
        self.assertEqual(packet.meal_service_windows[MealWindowName.STAFF_BREAK].start_seconds,
                         schedule.break_start_seconds)
        self.assertEqual(packet.meal_service_windows[MealWindowName.STAFF_BREAK].end_seconds,
                         schedule.break_end_seconds)


class MealSeatWaitChoiceTests(SimpleTestCase):
    def test_patience_maps_to_the_frozen_bounded_wait_budget(self):
        policy = MealSeatWaitPolicy(minimum_seconds=300, maximum_seconds=1_800)

        self.assertEqual(meal_seat_wait_seconds(0, policy), 300)
        self.assertEqual(meal_seat_wait_seconds(0.5, policy), 1_050)
        self.assertEqual(meal_seat_wait_seconds(1, policy), 1_800)
        self.assertEqual(meal_seat_wait_seconds(0.5, {"minimum_seconds": 10,
                                                       "maximum_seconds": 30}), 20)
        for value in (-0.01, 1.01):
            with self.assertRaisesRegex(ValueError, "normalized"):
                meal_seat_wait_seconds(value, policy)

    def test_seat_wait_packet_offers_purposeful_wait_and_only_interruptible_alternatives(self):
        current = ActivityInterruptionContext(
            activity_id="activity-1", activity_code=ActivityName.EAT,
            status=ActivityStatusName.WAITING_RESOURCE, stage=ActivityStageName.SERVICE,
            remaining_seconds=600, wait_reason=ActivityWaitReasonName.SEATING,
        )
        seat_wait = MealSeatWaitContext(activity_id="activity-1", people_ahead=2,
                                        requested_at=64_800,
                                        deadline_at=64_800 + meal_seat_wait_seconds(0.5))
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.7,
                        "recreation": 0.8, "danger": 0.0}).model_copy(update={
                            "activity_id": "activity-1",
                            "known_location_codes": ["room-a", "restaurant", "lounge"],
                        })
        locations = [
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest"], "setting": "dining"},
            {"id": "room-a", "name": "Room A", "activities": ["rest", "watch_tv", "read"],
             "access_roles": ["guest"], "setting": "private"},
            {"id": "lounge", "name": "Lounge", "activities": ["watch_tv", "read"],
             "access_roles": ["guest"], "setting": "communal"},
        ]

        options = build_options(person, locations, reachable_location_codes={
            "restaurant", "room-a", "lounge",
        }, simulation_time=64_800, current_activity=current, meal_seat_wait=seat_wait)

        wait = next(option for option in options if isinstance(option, MealSeatWaitOption))
        activities = [option for option in options if isinstance(option, DecisionOption)]
        self.assertEqual((wait.people_ahead, wait.deadline_at),
                         (2, 64_800 + meal_seat_wait_seconds(0.5)))
        self.assertNotIn(ActivityName.EAT.value, {option.activity_code for option in activities})
        self.assertTrue(activities)
        self.assertTrue(all(option.interrupts_activity == current for option in activities))

        packet = freeze_packet(
            "seat-wait", 64_800, person, locations, [],
            reachable_location_codes={"restaurant", "room-a", "lounge"},
            current_activity=current, meal_seat_wait=seat_wait,
        )
        self.assertEqual(packet.meal_seat_wait.people_ahead, 2)
        self.assertEqual(sum(isinstance(option, MealSeatWaitOption) for option in packet.options), 1)

    def test_meal_preparation_cannot_use_seat_wait_or_activity_interruption_context(self):
        current = ActivityInterruptionContext(
            activity_id="activity-1", activity_code=ActivityName.EAT,
            status=ActivityStatusName.WAITING_RESOURCE, stage=ActivityStageName.SERVICE,
            remaining_seconds=600, wait_reason=ActivityWaitReasonName.MEAL_PREPARATION,
        )
        seat_wait = MealSeatWaitContext(activity_id="activity-1", people_ahead=0,
                                        requested_at=64_800,
                                        deadline_at=64_800 + meal_seat_wait_seconds(0.5))
        person = guest({"hunger": 0.8, "thirst": 0.1, "fatigue": 0.7,
                        "recreation": 0.8, "danger": 0.0}).model_copy(update={
                            "activity_id": "activity-1",
                            "known_location_codes": ["room-a", "restaurant"],
                        })
        locations = [
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest"], "setting": "dining"},
            {"id": "room-a", "name": "Room A", "activities": ["rest"],
             "access_roles": ["guest"], "setting": "private"},
        ]

        with self.assertRaisesRegex(ValidationError, "interruptible activity"):
            freeze_packet(
                "preparation-wait", 64_800, person, locations, [],
                reachable_location_codes={"restaurant", "room-a"},
                current_activity=current, meal_seat_wait=seat_wait,
            )


def guest(needs=None):
    return PersonState(
        id="guest-1", name="Sam", role="guest", age=34, gender="nonbinary",
        party_code="party-a", conditions={"wet": True}, location_id="room-a",
        known_location_codes=["room-a", "lounge"],
        needs=needs or {"hunger": 0.15, "thirst": 0.1, "fatigue": 0.1,
                        "recreation": 0.7, "danger": 0.05},
        traits={"composure": 0.7, "risk_tolerance": 0.5, "social_preference": 0.5,
                "patience": 0.5},
    )


def hotel_locations():
    return [
        {"id": "room-a", "name": "Room A", "activities": ["rest", "watch_tv", "read"],
         "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"},
        {"id": "room-b", "name": "Room B", "activities": ["rest", "watch_tv", "read"],
         "access_roles": ["guest", "staff"], "party_code": "party-b", "setting": "private"},
        {"id": "lounge", "name": "Lounge", "activities": ["drink_water", "watch_tv", "read", "play_games"],
         "access_roles": ["guest", "staff"], "setting": "communal"},
        {"id": "staff-room", "name": "Staff room", "activities": ["rest", "read"],
         "access_roles": ["staff"], "setting": "staff_only"},
    ]


def road_status(owner, value, learned_at, effective_at, source, *, evidence_id=None, correction_of=None):
    evidence = {
        "owner_id": owner, "subject_kind": "world", "subject_id": "road", "predicate": "status",
        "value": value, "kind": "reported", "source": source,
        "learned_at": learned_at, "effective_at": effective_at,
    }
    if evidence_id is not None:
        evidence["evidence_id"] = evidence_id
    if correction_of is not None:
        evidence["correction_of_id"] = correction_of
    return evidence


class EvidencePredicateVocabularyTests(SimpleTestCase):
    def test_personal_experience_predicates_have_codex_meanings(self):
        for predicate in EvidencePredicate:
            with self.subTest(predicate=predicate.value):
                self.assertTrue(CODEX[predicate.value].strip())


class NoticeInterpretationOptionIsolationTests(SimpleTestCase):
    def test_direct_notice_choice_and_activity_share_the_phase_composer(self):
        person = guest().model_copy(update={
            "location_id": "reception",
            "known_location_codes": ["room-a", "lounge", "reception"],
        })
        locations = hotel_locations() + [{
            "id": "reception", "name": "Reception", "activities": ["read"],
            "access_roles": ["guest", "staff"], "setting": "communal",
        }]
        shared = {
            "reachable_location_codes": {"room-a", "lounge", "reception"},
            "notice_read_reason": NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN,
            "notice_read_posted_event_sequence": 17,
            "decision_phase_enabled": True,
        }
        intent_packet = freeze_packet("notice-intent", 64_800, person, locations, [], **shared)
        self.assertEqual(intent_packet.contract_version, 41)
        self.assertEqual(intent_packet.decision_envelope.phase, DecisionPhaseName.INTENTION)
        self.assertIn(IntentionName.HANDLE_NOTICE, {option.intention_code for option in intent_packet.options})
        self.assertTrue(all(isinstance(option, IntentionChoiceOption) for option in intent_packet.options))

        action_person = person.model_copy(update={"intention": IntentionName.HANDLE_NOTICE})
        action_packet = freeze_packet("notice-action", 64_800, action_person, locations, [], **shared)
        self.assertEqual(action_packet.decision_envelope.phase, DecisionPhaseName.ACTION)
        self.assertEqual(action_packet.decision_envelope.active_intention, IntentionName.HANDLE_NOTICE.value)
        self.assertEqual(len(action_packet.options), 1)
        self.assertIsInstance(action_packet.options[0], NoticeReadOption)

    def test_action_phase_rejects_a_candidate_for_a_different_intention(self):
        person = guest().model_copy(update={
            "location_id": "reception",
            "known_location_codes": ["room-a", "lounge", "reception"],
            "intention": IntentionName.HANDLE_NOTICE,
        })
        locations = hotel_locations() + [{
            "id": "reception", "name": "Reception", "activities": ["read"],
            "access_roles": ["guest", "staff"], "setting": "communal",
        }]
        packet = freeze_packet(
            "notice-action", 64_800, person, locations, [],
            reachable_location_codes={"room-a", "lounge", "reception"},
            notice_read_reason=NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN,
            notice_read_posted_event_sequence=17, decision_phase_enabled=True,
        )
        data = packet.model_dump(mode="json")
        option_id = packet.options[0].id
        data["options"] = [{
            "id": option_id, "kind": "read", "activity_code": "read",
            "intention_code": IntentionName.RECREATION.value,
            "setting": "communal", "reason": "recreation pressure",
            "label": "Read", "estimated_duration_seconds": 300,
        }]

        with self.assertRaisesRegex(ValidationError, "candidate intention must match"):
            type(packet).model_validate(data)

        mismatched_adapter = packet.model_dump(mode="json")
        mismatched_adapter["decision_envelope"]["candidate_intentions"][option_id] = (
            IntentionName.RECREATION.value
        )
        with self.assertRaisesRegex(ValidationError, "action candidates must match"):
            type(packet).model_validate(mismatched_adapter)

    def test_intention_and_action_phases_keep_shared_interruptibility_validation(self):
        person = guest().model_copy(update={
            "location_id": "reception",
            "known_location_codes": ["room-a", "lounge", "reception"],
        })
        locations = hotel_locations() + [{
            "id": "reception", "name": "Reception", "activities": ["read"],
            "access_roles": ["guest", "staff"], "setting": "communal",
        }]
        shared = {
            "reachable_location_codes": {"room-a", "lounge", "reception"},
            "notice_read_reason": NoticeReadReasonName.BREAKFAST_STATUS_UNCERTAIN,
            "notice_read_posted_event_sequence": 17, "decision_phase_enabled": True,
        }
        packets = [
            freeze_packet("notice-intent", 64_800, person, locations, [], **shared),
            freeze_packet("notice-action", 64_800, person.model_copy(update={
                "intention": IntentionName.HANDLE_NOTICE,
            }), locations, [], **shared),
        ]
        for packet in packets:
            with self.subTest(phase=packet.decision_envelope.phase):
                data = packet.model_dump(mode="json")
                data["active_activity"] = {
                    "activity_id": "different-owner-activity", "activity_code": "read",
                    "status": "running", "stage": "service", "remaining_seconds": 120,
                }

                with self.assertRaisesRegex(ValidationError, "interruptible activity"):
                    type(packet).model_validate(data)

    def test_notice_projection_reaches_packet_without_changing_eligible_options(self):
        person = guest()
        locations = hotel_locations()
        empty_packet = freeze_packet(
            "same-request", 64_800, person, locations, [],
            reachable_location_codes={item["id"] for item in locations},
            notice_interpretations={"beliefs": [], "has_older_interpretations": False},
        )
        populated_packet = freeze_packet(
            "same-request", 64_800, person, locations, [],
            reachable_location_codes={item["id"] for item in locations},
            notice_interpretations={"beliefs": [{
                "notice_event_sequence": 11, "read_event_sequence": 12,
                "best_understanding": "Breakfast is unavailable.", "uncertainty": 0.2,
                "learned_at": 64_700, "effective_at": 64_700,
            }], "has_older_interpretations": False},
        )

        self.assertEqual(len(populated_packet.notice_interpretations.beliefs), 1)
        self.assertEqual(populated_packet.options, empty_packet.options)


class PersonalUnderstandingTests(SimpleTestCase):
    def test_same_status_from_multiple_sources_is_one_consistent_claim(self):
        claims = project_understanding("guest-1", [
            road_status("guest-1", "closed", 20, 10, "manager"),
            road_status("guest-1", "closed", 21, 10, "receptionist"),
        ], as_of=21)

        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].status, "consistent")
        self.assertEqual(claims[0].value, "closed")
        self.assertEqual([source.source for source in claims[0].evidence],
                         ["manager", "receptionist"])

    def test_same_effective_time_conflict_stays_disputed_instead_of_latest_wins(self):
        claims = project_understanding("guest-1", [
            road_status("guest-1", "closed", 20, 10, "manager"),
            road_status("guest-1", "open", 21, 10, "guest-rumor"),
        ], as_of=21)

        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].status, "disputed")
        self.assertIsNone(claims[0].value)
        self.assertEqual({source.value for source in claims[0].evidence}, {"closed", "open"})

    def test_latest_status_is_current_while_older_time_remains_in_evidence(self):
        claims = project_understanding("guest-1", [
            road_status("guest-1", "closed", 20, 10, "manager"),
            road_status("guest-1", "open", 30, 25, "receptionist"),
        ], as_of=30)

        self.assertEqual([(claim.effective_at, claim.value, claim.status) for claim in claims],
                         [(25, "open", "consistent")])

    def test_future_learned_conflict_does_not_change_earlier_understanding(self):
        evidence = [
            road_status("guest-1", "closed", 20, 10, "manager"),
            road_status("guest-1", "open", 30, 10, "receptionist"),
        ]

        at_20 = project_understanding("guest-1", evidence, as_of=20)
        at_30 = project_understanding("guest-1", evidence, as_of=30)

        self.assertEqual([(claim.status, claim.value) for claim in at_20], [("consistent", "closed")])
        self.assertEqual([(claim.status, claim.value) for claim in at_30], [("disputed", None)])

    def test_explicit_correction_revises_projection_but_keeps_source_record(self):
        original = road_status("guest-1", "open", 20, 10, "manager", evidence_id=12)
        correction = road_status("guest-1", "closed", 30, 10, "manager-correction",
                                 evidence_id=19, correction_of=12)

        before = project_understanding("guest-1", [original, correction], as_of=20)
        after = project_understanding("guest-1", [original, correction], as_of=30)

        self.assertEqual([(claim.status, claim.value) for claim in before], [("consistent", "open")])
        self.assertEqual([(claim.status, claim.value) for claim in after], [("corrected", "closed")])
        self.assertEqual([source.source for source in after[0].evidence], ["manager-correction"])

    def test_correction_chain_keeps_only_the_latest_linked_source(self):
        evidence = [
            road_status("guest-1", "open", 20, 10, "first", evidence_id=12),
            road_status("guest-1", "closed", 30, 10, "second", evidence_id=19, correction_of=12),
            road_status("guest-1", "open", 40, 10, "third", evidence_id=25, correction_of=19),
        ]

        claims = project_understanding("guest-1", evidence, as_of=40)

        self.assertEqual([(claim.status, claim.value) for claim in claims], [("corrected", "open")])
        self.assertEqual([source.source for source in claims[0].evidence], ["third"])

    def test_road_status_does_not_expire_without_a_declared_freshness_policy(self):
        claims = project_understanding("guest-1", [
            road_status("guest-1", "closed", 10, 10, "manager"),
        ], as_of=10_000_000)

        self.assertEqual([(claim.status, claim.value) for claim in claims], [("consistent", "closed")])

    def test_undeclared_fact_remains_evidence_without_becoming_a_current_claim(self):
        evidence = [{
            "owner_id": "guest-1", "subject_kind": "event", "subject_id": "arrival",
            "predicate": "occurred", "value": {"place": "lobby"}, "kind": "experienced",
            "source": "self", "learned_at": 10, "effective_at": 10,
        }]

        claims = project_understanding("guest-1", evidence, as_of=10)
        ledger = project_knowledge("guest-1", evidence, as_of=10)

        self.assertEqual(claims, [])
        self.assertEqual(len(ledger), 1)


class DriveDrivenOptionsTests(SimpleTestCase):
    def test_on_shift_manager_can_choose_grounded_water_need_before_guest_notice_task(self):
        manager = PersonState(
            id="staff-manager", name="Manager", role="staff", age=45, gender="female",
            location_id="lounge", known_location_codes=["lounge", "restaurant", "reception"],
            needs={"hunger": 0, "thirst": 0.9, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "hotel_manager", "title": "Hotel Manager",
                           "department": "management", "reports_to": None,
                           "schedule_code": "day_manager", "shift_code": "day",
                           "duty_state": "on_shift", "remaining_shift_seconds": 8 * 3_600},
        )
        task = {"code": "breakfast-notice", "template_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                "status": "available", "target_location_id": "reception",
                "target_location_name": "Reception", "owner_person_id": None,
                "travel_seconds": 60, "service_seconds": 900,
                "expires_at": 24 * 3_600}

        options = evaluate_options(
            manager,
            [{"id": "lounge", "name": "Lounge", "activities": [ActivityName.DRINK_WATER.value],
              "access_roles": ["staff"], "setting": "communal"},
             {"id": "restaurant", "name": "Restaurant",
              "activities": [ActivityName.DRINK_WATER.value],
              "access_roles": ["guest", "staff"], "setting": "dining"},
             {"id": "reception", "name": "Reception", "activities": ["read"],
              "access_roles": ["guest", "staff"], "setting": "quiet_public"}],
            reachable_location_codes={"lounge", "restaurant", "reception"},
            simulation_time=8 * 3_600, staff_tasks=[task],
        )

        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.activity_code == ActivityName.DRINK_WATER.value
                            for option in options))
        self.assertEqual(len([option for option in options if isinstance(option, StaffWorkOption)
                              and option.task_code == StaffWorkName.GUEST_NOTICE_POSTING]), 3)

    def test_off_shift_manager_may_volunteer_for_notice_but_it_is_not_shift_duty(self):
        manager = PersonState(
            id="staff-manager", name="Manager", role="staff", age=45, gender="female",
            location_id="lounge", known_location_codes=["lounge", "reception"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "hotel_manager", "title": "Hotel Manager",
                           "department": "management", "reports_to": None,
                           "schedule_code": "day_manager", "shift_code": "day",
                           "duty_state": "off_shift", "remaining_shift_seconds": 0},
        )
        task = {"code": "breakfast-notice", "template_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                "status": "available", "target_location_id": "reception",
                "target_location_name": "Reception", "owner_person_id": None,
                "travel_seconds": 60, "service_seconds": 300, "expires_at": 24 * 3_600}

        options = evaluate_options(
            manager,
            [{"id": "lounge", "name": "Lounge", "activities": [],
              "access_roles": ["staff"], "setting": "communal"},
             {"id": "reception", "name": "Reception", "activities": [],
              "access_roles": ["guest", "staff"], "setting": "quiet_public"}],
            reachable_location_codes={"lounge", "reception"}, simulation_time=19 * 3_600,
            staff_tasks=[task],
        )

        notice = next(option for option in options
                      if isinstance(option, StaffWorkOption)
                      and option.task_code == StaffWorkName.GUEST_NOTICE_POSTING)
        self.assertEqual(notice.commitment, StaffWorkCommitmentName.VOLUNTARY)
        self.assertTrue(notice.label.startswith("Volunteer:"))
        self.assertEqual(len([option for option in options if isinstance(option, StaffWorkOption)
                             and option.task_code == StaffWorkName.GUEST_NOTICE_POSTING]), 3)

    def test_on_shift_staff_prioritize_available_role_work_over_reading(self):
        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="lounge", known_location_codes=["lounge", "kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0.9, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "day_cook_early", "shift_code": "day",
                           "duty_state": "on_shift", "remaining_shift_seconds": 28_800},
        )
        locations = [
            {"id": "lounge", "name": "Lounge", "activities": ["read"],
             "access_roles": ["staff"], "setting": "communal"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
        ]
        task = {"code": "kitchen-preparation:day-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None,
                "travel_seconds": 120, "service_seconds": 900,
                "meal_demand": {"pending_orders": 3, "orders_in_preparation": 1,
                                "oldest_wait_seconds": 720, "free_slots": 2,
                                "slot_capacity": 4, "preparation_seconds": 900}}

        options = evaluate_options(
            cook, locations, reachable_location_codes={"lounge", "kitchen"},
            simulation_time=10 * 3_600, staff_tasks=[task],
        )

        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action.value == "accept" for option in options))
        work = next(option for option in options if isinstance(option, StaffWorkOption)
                    and option.action.value == "accept")
        self.assertEqual(work.meal_demand.pending_orders, 3)
        self.assertEqual(work.meal_demand.oldest_wait_seconds, 720)
        self.assertEqual(work.remaining_shift_seconds, 28_800)
        self.assertFalse(any(isinstance(option, DecisionOption)
                             and option.activity_code == ActivityName.READ.value for option in options))

    def test_off_shift_staff_can_read_or_volunteer_for_outstanding_work(self):
        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="lounge", known_location_codes=["lounge", "kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0.9, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "day_cook_early", "shift_code": "day",
                           "duty_state": "off_shift", "remaining_shift_seconds": 0},
        )
        locations = [
            {"id": "lounge", "name": "Lounge", "activities": ["read"],
             "access_roles": ["staff"], "setting": "communal"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
        ]
        task = {"code": "kitchen-preparation:day-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None,
                "travel_seconds": 120, "service_seconds": 1_800,
                "expires_at": 24 * 3_600}

        options = evaluate_options(
            cook, locations, reachable_location_codes={"lounge", "kitchen"},
            simulation_time=19 * 3_600, staff_tasks=[task],
        )

        volunteer = next(option for option in options if isinstance(option, StaffWorkOption)
                         and option.action.value == "accept")
        self.assertEqual(volunteer.commitment, StaffWorkCommitmentName.VOLUNTARY)
        self.assertTrue(volunteer.label.startswith("Volunteer:"))
        self.assertIn("does not count toward scheduled coverage", volunteer.reason)
        self.assertTrue(any(isinstance(option, DecisionOption)
                            and option.activity_code == ActivityName.READ.value for option in options))

    def test_rostered_cook_keeps_meal_window_duty_after_shift_until_queue_clears(self):
        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0.9, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "day_cook_late", "shift_code": "day",
                           "duty_state": "off_shift", "remaining_shift_seconds": 0},
        )
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}
        task = {"code": "kitchen-preparation:meal-window-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None,
                "meal_service_window": "dinner", "meal_window_open_at": 61_200,
                "meal_window_close_at": 72_000, "rostered_meal_window_duty": True,
                "travel_seconds": 0, "service_seconds": 900, "expires_at": 80_000}

        options = evaluate_options(
            cook, [kitchen], reachable_location_codes={"kitchen"},
            simulation_time=68_400, staff_tasks=[task],
        )

        accept = next(option for option in options if isinstance(option, StaffWorkOption)
                      and option.task_id == task["code"]
                      and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(accept.commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        self.assertTrue(accept.rostered_meal_window_duty)
        self.assertFalse(accept.label.startswith("Volunteer:"))
        self.assertIsNone(accept.remaining_shift_seconds)

    def test_cook_starting_mid_meal_window_gets_shift_duty_but_no_extension(self):
        cook = PersonState(
            id="cook-overnight", name="Jordan Cook", role="staff", age=31, gender="male",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0.9, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "overnight_cook_early", "shift_code": "overnight",
                           "duty_state": "on_shift", "remaining_shift_seconds": 39_600},
        )
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}
        task = {"code": "kitchen-preparation:dinner-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None,
                "meal_service_window": "dinner", "meal_window_open_at": 61_200,
                "meal_window_close_at": 72_000, "rostered_meal_window_duty": False,
                "travel_seconds": 0, "service_seconds": 900, "expires_at": 80_000}

        on_shift_options = evaluate_options(
            cook, [kitchen], reachable_location_codes={"kitchen"},
            simulation_time=19 * 3_600, staff_tasks=[task],
        )
        on_shift_accept = next(option for option in on_shift_options
                               if isinstance(option, StaffWorkOption)
                               and option.task_id == task["code"]
                               and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(on_shift_accept.commitment, StaffWorkCommitmentName.SHIFT_DUTY)
        self.assertFalse(on_shift_accept.rostered_meal_window_duty)

        after_shift_profile = cook.staff_profile.model_copy(update={
            "duty_state": "off_shift", "remaining_shift_seconds": 0,
        })
        after_shift = cook.model_copy(update={"staff_profile": after_shift_profile})
        after_shift_options = evaluate_options(
            after_shift, [kitchen], reachable_location_codes={"kitchen"},
            simulation_time=21 * 3_600, staff_tasks=[task],
        )
        after_shift_accept = next(option for option in after_shift_options
                                  if isinstance(option, StaffWorkOption)
                                  and option.task_id == task["code"]
                                  and option.action == StaffWorkActionName.ACCEPT)
        self.assertEqual(after_shift_accept.commitment, StaffWorkCommitmentName.VOLUNTARY)
        self.assertFalse(after_shift_accept.rostered_meal_window_duty)

    def test_pressure_deferral_review_backoff_is_monotonic_and_bounded(self):
        self.assertEqual(pressure_deferral_review_interval(0), 900)
        self.assertEqual(pressure_deferral_review_interval(1), 1_800)
        self.assertEqual(pressure_deferral_review_interval(4), 14_400)
        self.assertEqual(pressure_deferral_review_interval(10_000), 14_400)

    def test_supervisor_offer_pairs_available_work_with_an_eligible_direct_report(self):
        supervisor = PersonState(
            id="head-chef", name="Taylor Chef", role="staff", age=44, gender="female",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "head_chef", "title": "Head Chef", "department": "kitchen",
                           "reports_to": {"id": "manager", "name": "Manager",
                                           "job_code": "hotel_manager"}},
        )
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}
        task = {"code": "kitchen-preparation:day-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None}

        options = evaluate_options(
            supervisor, [kitchen], reachable_location_codes={"kitchen"}, staff_tasks=[task],
            direct_reports=[{"id": "cook-1", "name": "Morgan Cook", "job_code": "cook"}],
        )

        offers = [option for option in options if option.kind == "staff_task_offer"]
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].task_id, "kitchen-preparation:day-1")
        self.assertEqual(offers[0].target_person_id, "cook-1")
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in options))

    def test_staff_work_options_keep_provider_visible_order_in_frozen_packet(self):
        manager = PersonState(
            id="manager", name="Morgan Manager", role="staff", age=44, gender="female",
            location_id="staff-room",
            known_location_codes=["staff-room", "reception", "kitchen", "room-001"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "hotel_manager", "title": "Hotel Manager",
                           "department": "management", "reports_to": None,
                           "schedule_code": "day_manager", "shift_code": "day",
                           "duty_state": "on_shift", "remaining_shift_seconds": 25_200},
        )
        locations = [
            {"id": "staff-room", "name": "Staff room", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "reception", "name": "Reception", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "room-001", "name": "Room 1", "activities": [],
             "access_roles": ["guest", "staff"], "party_code": "party-001", "setting": "private"},
        ]
        tasks = [
            {"code": "room-cleaning:room-001", "template_code": "guest_room_cleaning",
             "status": "available", "target_location_id": "room-001",
             "target_location_name": "Room 1", "owner_person_id": None},
            {"code": "notice:breakfast", "template_code": "guest_notice_posting",
             "status": "available", "target_location_id": "reception",
             "target_location_name": "Reception", "owner_person_id": None,
             "travel_seconds": 60, "service_seconds": 900, "expires_at": 50_000},
            {"code": "kitchen-prep:day-1", "template_code": "kitchen_preparation",
             "status": "available", "target_location_id": "kitchen",
             "target_location_name": "Kitchen", "owner_person_id": None},
        ]
        reports = [
            {"id": "cook-1", "name": "Morgan Cook", "job_code": "cook",
             "eligible_task_codes": ["kitchen-prep:day-1"],
             "report_estimates": {"kitchen-prep:day-1": 900}},
            {"id": "housekeeper", "name": "Casey Housekeeper", "job_code": "housekeeper",
             "eligible_task_codes": ["room-cleaning:room-001"],
             "report_estimates": {"room-cleaning:room-001": 900}},
        ]
        packet = freeze_packet(
            "staff-work-order", 36_000, manager, locations, [],
            reachable_location_codes={"staff-room", "reception", "kitchen", "room-001"},
            staff_tasks=tasks, direct_reports=reports,
        )

        self.assertEqual(
            [option.id for option in packet.options if option.kind in {"task", "staff_task_offer"}],
            [
                "task:notice:breakfast:accept:status_only",
                "task:notice:breakfast:accept:status_and_source",
                "task:notice:breakfast:accept:status_source_and_unknown_reopening",
                "task-offer:kitchen-prep:day-1:offer:cook-1",
                "task-category-offer:guest_room_cleaning:housekeeper",
            ],
        )

    def test_housekeeping_supervisor_offers_do_not_grow_with_room_count(self):
        supervisor = PersonState(
            id="manager", name="Morgan Manager", role="staff", age=44, gender="female",
            location_id="corridor", known_location_codes=["corridor"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "hotel_manager", "title": "Hotel Manager", "department": "management",
                           "reports_to": None, "schedule_code": "day_manager", "shift_code": "day",
                           "duty_state": "on_shift", "remaining_shift_seconds": 25_200},
        )
        locations = [{"id": "corridor", "name": "Corridor", "activities": [],
                      "access_roles": ["staff"], "setting": "quiet_public"}]
        tasks = [{"code": f"guest_room_cleaning:room-{index:03}:001",
                  "template_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                  "status": "available", "target_location_id": "corridor",
                  "target_location_name": "Room", "owner_person_id": None}
                 for index in range(1, 54)]
        report = {"id": "housekeeper", "name": "Casey Housekeeper", "job_code": "housekeeper",
                  "eligible_task_codes": [task["code"] for task in tasks]}

        offers = [option for option in evaluate_options(
            supervisor, locations, reachable_location_codes={"corridor"}, staff_tasks=tasks,
            direct_reports=[report],
        ) if option.kind == "staff_task_offer"]

        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].target_person_id, "housekeeper")
        self.assertEqual(offers[0].task_code, StaffWorkName.GUEST_ROOM_CLEANING)

    def test_task_offer_is_suppressed_without_available_work_or_an_eligible_direct_report(self):
        supervisor = PersonState(
            id="head-chef", name="Taylor Chef", role="staff", age=44, gender="female",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.7, "risk_tolerance": 0.4, "social_preference": 0.5},
            staff_profile={"job_code": "head_chef", "title": "Head Chef", "department": "kitchen",
                           "reports_to": {"id": "manager", "name": "Manager",
                                           "job_code": "hotel_manager"}},
        )
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}
        task = {"code": "kitchen-preparation:day-1",
                "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None}
        ineligible_report = [{"id": "receptionist", "name": "Alex Reception", "job_code": "receptionist"}]

        without_task = evaluate_options(
            supervisor, [kitchen], reachable_location_codes={"kitchen"}, direct_reports=ineligible_report,
        )
        with_ineligible_report = evaluate_options(
            supervisor, [kitchen], reachable_location_codes={"kitchen"}, staff_tasks=[task],
            direct_reports=ineligible_report,
        )

        self.assertEqual(without_task, [])
        self.assertFalse(any(option.kind == "staff_task_offer" for option in with_ineligible_report))

    def test_recipient_sees_only_their_own_offer_and_not_an_ordinary_claim(self):
        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="staff-room", known_location_codes=["kitchen", "staff-room"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "overnight_cook_early", "shift_code": "overnight",
                           "duty_state": "on_shift", "remaining_shift_seconds": 43_200},
        )
        locations = [
            {"id": "staff-room", "name": "Staff room", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
        ]
        offer = {"code": "kitchen-preparation:day-1",
                 "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                 "status": "offered", "target_location_id": "kitchen",
                 "target_location_name": "Kitchen", "owner_person_id": None,
                 "offered_to_person_id": "cook-1", "offered_by_person_id": "head-chef",
                 "offer_expires_at": 66_000}
        another_persons_offer = {**offer, "code": "kitchen-preparation:day-2",
                                 "offered_to_person_id": "cook-2"}

        options = evaluate_options(
            cook, locations, reachable_location_codes={"kitchen", "staff-room"},
            staff_tasks=[offer, another_persons_offer],
        )

        self.assertEqual({option.action.value for option in options if option.kind == "staff_task_offer"},
                         {"accept", "decline"})
        self.assertEqual({option.task_id for option in options if option.kind == "staff_task_offer"},
                         {"kitchen-preparation:day-1"})
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in options))

    def test_recipient_with_paused_owned_work_can_decline_but_not_accept_another_task(self):
        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "overnight_cook_early", "shift_code": "overnight",
                           "duty_state": "on_shift", "remaining_shift_seconds": 43_200},
        )
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}
        tasks = [
            {"code": "kitchen-preparation:offered", "template_code": "kitchen_preparation",
             "status": "offered", "target_location_id": "kitchen",
             "target_location_name": "Kitchen", "owner_person_id": None,
             "offered_to_person_id": "cook-1", "offered_by_person_id": "head-chef",
             "offer_expires_at": 66_000},
            {"code": "kitchen-preparation:paused", "template_code": "kitchen_preparation",
             "status": "paused", "target_location_id": "kitchen",
             "target_location_name": "Kitchen", "owner_person_id": "cook-1"},
        ]

        options = evaluate_options(cook, [kitchen], reachable_location_codes={"kitchen"}, staff_tasks=tasks)
        offer_actions = {option.action.value for option in options
                         if option.kind == "staff_task_offer"
                         and option.task_id == "kitchen-preparation:offered"}

        self.assertEqual(offer_actions, {"decline"})

    def test_thirsty_person_gets_local_water_option(self):
        person = guest({"hunger": 0.1, "thirst": 0.4, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0})
        room = {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"}

        options = build_options(person, [room])
        water = [option for option in options if isinstance(option, DecisionOption)
                 and option.intention_code.value == "get_water"]

        self.assertEqual(len(water), 1)
        self.assertEqual(water[0].activity_code, "drink_water")
        self.assertIsNone(water[0].target_location_id)

    def test_water_option_is_suppressed_after_the_drink_clears_thirst(self):
        person = guest({"hunger": 0.1, "thirst": 0.0, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0})
        room = {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"}

        options = build_options(person, [room])

        self.assertFalse(any(isinstance(option, DecisionOption) and option.activity_code == "drink_water"
                             for option in options))

    def test_single_pressure_activity_gets_a_grounded_defer_until_review_choice(self):
        person = guest({"hunger": 0.1, "thirst": 0.4, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0})
        room = {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"}

        options = build_options(person, [room])

        self.assertEqual({type(option) for option in options}, {DecisionOption, PressureDeferralOption})
        defer = next(option for option in options if isinstance(option, PressureDeferralOption))
        self.assertEqual(defer.pressure.value, "thirst")
        self.assertEqual(defer.review_at, 64_800 + defer.review_interval_seconds)
        self.assertIn("does not require it", defer.reason)

    def test_pressure_deferral_is_not_added_when_guest_has_a_party_invitation_choice(self):
        person = guest({"hunger": 0.1, "thirst": 0.4, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0})
        room = {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"}
        invitation = {
            "invitation_id": "invitation-1", "plan_id": "plan-1",
            "initiator_id": "guest-2", "initiator_name": "Alex Guest",
            "service_window": "dinner", "opening_at": 70_000,
            "source_event_sequence": 12, "status": "pending",
        }

        packet = freeze_packet(
            "request-1", 64_800, person, [room], [],
            reachable_location_codes={"room-a"}, party_meal_invitations=[invitation],
        )

        self.assertEqual(sum(isinstance(option, DecisionOption) for option in packet.options), 1)
        self.assertEqual(sum(isinstance(option, PressureDeferralOption) for option in packet.options), 0)
        self.assertEqual([option.activity_code for option in packet.options
                          if isinstance(option, DecisionOption)], ["drink_water"])
        self.assertEqual({option.action.value for option in packet.options if option.kind == "party_meal"},
                         {"accept", "decline"})

    def test_deferral_is_not_added_to_multi_activity_or_staff_task_choices(self):
        thirsty_guest = PersonState.model_validate({
            **guest({"hunger": 0.4, "thirst": 0.4, "fatigue": 0.1,
                     "recreation": 0.1, "danger": 0.0}).model_dump(),
            "known_location_codes": ["room-a", "restaurant"],
        })
        locations = [
            {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
             "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
        ]
        multi_options = build_options(thirsty_guest, locations)
        self.assertEqual(sum(isinstance(option, PressureDeferralOption) for option in multi_options), 0)

        cook = PersonState(
            id="cook-1", name="Morgan Cook", role="staff", age=31, gender="male",
            location_id="kitchen", known_location_codes=["kitchen"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.6, "risk_tolerance": 0.5, "social_preference": 0.4},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Taylor Chef",
                                           "job_code": "head_chef"},
                           "schedule_code": "overnight_cook_early", "shift_code": "overnight",
                           "duty_state": "on_shift", "remaining_shift_seconds": 43_200},
        )
        task = {"code": "kitchen-preparation:day-1", "template_code": "kitchen_preparation",
                "status": "available", "target_location_id": "kitchen", "owner_person_id": None}
        task_options = evaluate_options(
            cook, [{"id": "kitchen", "name": "Kitchen", "activities": [],
                    "access_roles": ["staff"], "setting": "staff_only"}],
            reachable_location_codes={"kitchen"}, staff_tasks=[task],
        )
        self.assertEqual(len(task_options), 1)
        self.assertFalse(any(isinstance(option, PressureDeferralOption) for option in task_options))

    def test_active_pressure_deferral_suppresses_only_its_activity_until_review(self):
        person = PersonState.model_validate({
            **guest({"hunger": 0.1, "thirst": 0.4, "fatigue": 0.1,
                     "recreation": 0.1, "danger": 0.0}).model_dump(),
            "pressure_deferrals": {"thirst": {"review_at": 70_000, "repeat_count": 1}},
        })
        room = {"id": "room-a", "name": "Room A", "activities": ["drink_water"],
                "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"}

        before_review = evaluate_options(person, [room], reachable_location_codes={"room-a"},
                                         simulation_time=69_999)
        at_review = evaluate_options(person, [room], reachable_location_codes={"room-a"},
                                     simulation_time=70_000)

        self.assertEqual(before_review, [])
        self.assertEqual(sum(isinstance(option, DecisionOption) for option in at_review), 1)
        defer = next(option for option in at_review if isinstance(option, PressureDeferralOption))
        self.assertEqual(defer.review_interval_seconds, 1_800)

    def test_local_only_water_is_not_offered_as_a_remote_destination(self):
        person = guest({"hunger": 0.1, "thirst": 0.4, "fatigue": 0.1,
                        "recreation": 0.1, "danger": 0.0})
        lounge = {"id": "lounge", "name": "Lounge", "activities": ["drink_water"],
                  "access_roles": ["guest", "staff"], "setting": "communal"}

        options = build_options(person, [lounge])

        self.assertFalse(any(option.target_location_id == "lounge" for option in options))

    def test_staff_work_access_does_not_offer_personal_activities_in_guest_bedrooms(self):
        staff = PersonState(
            id="staff-cook", name="Casey Cook", role="staff", age=30, gender="female",
            party_code=None, conditions={}, location_id="staff-room",
            known_location_codes=["room-a", "staff-room", "lounge"],
            needs={"hunger": 0.1, "thirst": 0.1, "fatigue": 0.8,
                   "recreation": 0.8, "danger": 0.0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "social_preference": 0.5},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Chef", "job_code": "head_chef"}},
        )
        locations = [
            {"id": "room-a", "name": "Room A", "activities": ["read", "rest", "watch_tv"],
             "access_roles": ["guest", "staff"], "party_code": "party-a", "setting": "private"},
            {"id": "staff-room", "name": "Staff room", "activities": ["read", "rest", "watch_tv"],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "lounge", "name": "Lounge", "activities": ["read", "watch_tv", "play_games"],
             "access_roles": ["guest", "staff"], "setting": "communal"},
        ]

        options = build_options(staff, locations)
        personal_options = [option for option in options if isinstance(option, DecisionOption)]

        self.assertFalse(any(option.target_location_id == "room-a" for option in personal_options))
        self.assertTrue(any(option.activity_code == "rest" and option.target_location_id is None
                            for option in personal_options))
        self.assertTrue(any(option.activity_code == "watch_tv" and option.target_location_id == "lounge"
                            for option in personal_options))

    def test_lounge_drink_is_not_a_thirst_option(self):
        self.assertNotIn("drink", {activity.value for activity in ActivityName})

    def test_staff_break_keeps_meal_available_without_offering_new_work(self):
        person = PersonState(
            id="cook-1", name="Casey Cook", role="staff", age=30, gender="female",
            location_id="staff-room", known_location_codes=["staff-room", "restaurant", "kitchen"],
            needs={"hunger": 0.9, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "social_preference": 0.5},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Chef", "job_code": "head_chef"},
                           "schedule_code": "day_cook_early", "shift_code": "day",
                           "duty_state": "break_available", "remaining_shift_seconds": 8 * 3_600},
        )
        locations = [
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
            {"id": "staff-room", "name": "Staff room", "activities": ["eat"],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
        ]
        task = {"code": "kitchen-preparation:001", "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen", "owner_person_id": None}

        packet = freeze_packet(
            "request-1", 10 * 3_600, person, locations, [],
            reachable_location_codes={"restaurant", "staff-room", "kitchen"}, staff_tasks=[task],
        )

        self.assertTrue(any(isinstance(option, DecisionOption) and option.activity_code == "eat"
                            for option in packet.options))
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in packet.options))

    def test_staff_work_is_not_offered_when_its_target_is_not_known(self):
        person = PersonState(
            id="cook-1", name="Casey Cook", role="staff", age=30, gender="female",
            location_id="staff-room", known_location_codes=["staff-room"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "social_preference": 0.5},
            staff_profile={"job_code": "cook", "title": "Cook", "department": "kitchen",
                           "reports_to": {"id": "head-chef", "name": "Chef", "job_code": "head_chef"}},
        )
        task = {"code": "kitchen-preparation:001", "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "available", "target_location_id": "kitchen", "owner_person_id": None}
        kitchen = {"id": "kitchen", "name": "Kitchen", "activities": [],
                   "access_roles": ["staff"], "setting": "staff_only"}

        options = evaluate_options(
            person, [kitchen], reachable_location_codes={"kitchen"}, staff_tasks=[task],
        )

        self.assertEqual(options, [])

    def test_guest_room_cleaning_competes_with_needs_only_for_housekeeper_and_stays_bounded(self):
        locations = [
            {"id": "corridor", "name": "Corridor", "activities": [],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
            {"id": "restaurant", "name": "Restaurant", "activities": ["eat"],
             "access_roles": ["guest", "staff"], "setting": "dining"},
            {"id": "staff-room", "name": "Staff room", "activities": ["eat"],
             "access_roles": ["staff"], "setting": "staff_only"},
            {"id": "room-001", "name": "Room 1", "activities": ["rest"],
             "access_roles": ["guest", "staff"], "party_code": "party-001", "setting": "private"},
        ]
        housekeeper = PersonState(
            id="housekeeper-1", name="Casey", role="staff", age=30, gender="female",
            location_id="corridor", known_location_codes=["corridor", "restaurant", "staff-room", "room-001"],
            needs={"hunger": 0.9, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "patience": 0.5,
                    "social_preference": 0.5},
            staff_profile={"job_code": "housekeeper", "title": "Housekeeper",
                           "department": "housekeeping",
                           "reports_to": {"id": "manager", "name": "Manager",
                                           "job_code": "hotel_manager"},
                           "schedule_code": "day_housekeeper", "shift_code": "day",
                           "duty_state": "on_shift", "remaining_shift_seconds": 25_200},
        )
        cook = PersonState.model_validate({
            **housekeeper.model_dump(mode="python"),
            "id": "cook-1",
            "staff_profile": {"job_code": "cook", "title": "Cook", "department": "kitchen",
                              "reports_to": {"id": "head-chef", "name": "Chef",
                                              "job_code": "head_chef"},
                              "schedule_code": "day_cook_late", "shift_code": "day",
                              "duty_state": "on_shift", "remaining_shift_seconds": 25_200},
        })
        tasks = [{"code": f"guest_room_cleaning:room-{index:03}:001",
                  "template_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                  "status": "available", "target_location_id": "room-001",
                  "owner_person_id": None} for index in range(1, 90)]

        packet = work_packet("housekeeper-request", 11 * 3_600, housekeeper, locations, tasks)
        cook_options = evaluate_options(
            cook, locations, reachable_location_codes={location["id"] for location in locations},
            simulation_time=11 * 3_600, staff_tasks=tasks,
        )

        self.assertFalse(any(isinstance(option, DecisionOption) and option.activity_code == "eat"
                             for option in packet.options))
        self.assertEqual(sum(isinstance(option, StaffWorkOption) for option in packet.options), 1)
        self.assertLessEqual(len(packet.options), 255)
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in cook_options))

    def test_guest_room_cleaning_is_suppressed_when_the_room_is_unknown_unreachable_or_inaccessible(self):
        housekeeper = PersonState(
            id="housekeeper-1", name="Casey", role="staff", age=30, gender="female",
            location_id="corridor", known_location_codes=["corridor"],
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "patience": 0.5,
                    "social_preference": 0.5},
            staff_profile={"job_code": "housekeeper", "title": "Housekeeper",
                           "department": "housekeeping",
                           "reports_to": {"id": "manager", "name": "Manager",
                                           "job_code": "hotel_manager"}},
        )
        locations = [{"id": "room-001", "name": "Room 1", "activities": [],
                      "access_roles": ["guest", "staff"], "party_code": "party-001",
                      "setting": "private"}]
        task = {"code": "guest_room_cleaning:room-001:001",
                "template_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                "status": "available", "target_location_id": "room-001", "owner_person_id": None}

        unknown = evaluate_options(housekeeper, locations, reachable_location_codes={"room-001"},
                                   staff_tasks=[task])
        unreachable = evaluate_options(housekeeper, locations, reachable_location_codes=set(),
                                       staff_tasks=[task])

        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in unknown))
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in unreachable))

        on_shift_housekeeper = PersonState.model_validate({
            **housekeeper.model_dump(mode="python"),
            "known_location_codes": ["corridor", "room-001"],
            "staff_profile": {
                "job_code": "housekeeper", "title": "Housekeeper", "department": "housekeeping",
                "reports_to": {"id": "manager", "name": "Manager", "job_code": "hotel_manager"},
                "schedule_code": "day_housekeeper", "shift_code": "day",
                "duty_state": "on_shift", "remaining_shift_seconds": 25_200,
            },
        })
        inaccessible = evaluate_options(
            on_shift_housekeeper,
            [{"id": "room-001", "name": "Room 1", "activities": [],
              "access_roles": ["guest"], "party_code": "party-001", "setting": "private"}],
            reachable_location_codes={"room-001"}, simulation_time=11 * 3_600,
            staff_tasks=[task],
        )
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in inaccessible))

    def test_room_visit_response_options_require_the_persons_own_prompt(self):
        packet = freeze_packet(
            "request-1", 64_800, guest(), hotel_locations(), [],
            reachable_location_codes={"room-a", "lounge"},
            room_visit_requests=[{
                "request_id": "room-visit:cleaning-1:001",
                "purpose": StaffWorkName.GUEST_ROOM_CLEANING.value,
                "requested_at": 64_800, "deadline_at": 65_100,
            }],
        )
        response_options = [option for option in packet.options
                            if isinstance(option, RoomVisitResponseOption)]
        self.assertEqual({option.action for option in response_options},
                         set(RoomVisitResponseActionName))
        self.assertEqual(packet.room_visit_requests[0].request_id,
                         "room-visit:cleaning-1:001")

        invalid_packet = packet.model_dump(mode="json")
        invalid_packet["room_visit_requests"] = []
        with self.assertRaisesRegex(ValidationError, "own pending request"):
            type(packet).model_validate(invalid_packet)

    def test_work_key_choices_require_this_housekeepers_timed_out_request(self):
        person = PersonState(
            id="staff-housekeeper", name="Morgan Housekeeper", role="staff", age=35, gender="female",
            conditions={}, location_id="room-a", known_location_codes=["room-a"],
            staff_profile={"job_code": "housekeeper", "title": "Housekeeper",
                           "department": "housekeeping",
                           "reports_to": {"id": "staff-manager", "name": "Manager",
                                           "job_code": "hotel_manager"}},
            needs={"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}, traits={},
        )
        access_prompt = {"request_id": "room-visit:cleaning:001", "task_id": "cleaning:001",
                         "target_location_id": "room-a", "deadline_at": 65_000,
                         "permission_granted": False}
        packet = freeze_packet(
            "request-1", 65_000, person, hotel_locations(), [],
            reachable_location_codes={"room-a"}, room_visit_access=[access_prompt],
        )
        access_options = [option for option in packet.options if isinstance(option, RoomVisitAccessOption)]

        self.assertEqual({option.action for option in access_options}, set(RoomVisitAccessActionName))
        self.assertEqual(packet.room_visit_access[0].request_id, access_prompt["request_id"])

        invalid_packet = packet.model_dump(mode="json")
        invalid_packet["room_visit_access"][0]["occupant_ids"] = ["guest-1"]
        with self.assertRaisesRegex(ValidationError, "Extra inputs are not permitted"):
            type(packet).model_validate(invalid_packet)

    def test_recreation_activity_has_a_distinct_broad_intention(self):
        options = build_options(guest(), hotel_locations())
        reading = next(option for option in options if option.activity_code == "read")

        self.assertEqual(reading.intention_code, "recreation")
        self.assertNotEqual(reading.intention_code, reading.activity_code)

    def test_packet_explains_only_the_intentions_used_by_its_options(self):
        packet = build_packet("request-1", 64_800, guest(), hotel_locations(), [])

        self.assertEqual(set(packet.intention_definitions), {"recreation"})
        self.assertEqual(packet.intention_definitions["recreation"].pressure.value, "recreation")

    def test_packet_declares_per_order_preparation_and_slot_capacity(self):
        packet = build_packet("request-1", 64_800, guest(), hotel_locations(), [])

        self.assertEqual(packet.meal_slot_capacity, 4)
        self.assertEqual(packet.meal_preparation_seconds, 900)

    def test_built_packet_carries_the_canonical_codex_terms(self):
        person = guest(needs={"hunger": 0.15, "thirst": 0.1, "fatigue": 0.6,
                              "recreation": 0.7, "danger": 0.05})
        packet = build_packet("request-1", 64_800, person, hotel_locations(), [])

        self.assertIn("0 (no current pressure)", packet.terms["pressure"])
        self.assertIn("1 (highest defined urgency)", packet.terms["pressure"])
        self.assertIn("not probability", packet.terms["pressure"])
        self.assertIn("per simulated hour", packet.terms["pressure_rate"])
        self.assertIn("added to baseline", packet.terms["activity_ongoing_effect"])
        self.assertIn("64,800 seconds is Day 1 18:00", packet.terms["simulation_time"])
        self.assertIn("zero and one meanings", packet.terms["trait"])
        self.assertEqual(packet.activity_definitions["rest"].ongoing_effects_per_hour["fatigue"], -0.14)

    def test_high_recreation_pressure_has_private_and_communal_activity_choices(self):
        options = build_options(guest(), hotel_locations())

        pairs = {(option.activity_code, option.target_location_id, option.setting) for option in options}
        self.assertIn(("watch_tv", None, "private"), pairs)
        self.assertIn(("read", None, "private"), pairs)
        self.assertIn(("watch_tv", "lounge", "communal"), pairs)
        self.assertIn(("play_games", "lounge", "communal"), pairs)

    def test_guest_options_respect_party_rooms_and_staff_only_access(self):
        options = build_options(guest(), hotel_locations())

        targets = {option.target_location_id for option in options}
        self.assertNotIn("room-b", targets)
        self.assertNotIn("staff-room", targets)

    def test_personal_bedroom_amenities_require_the_guest_party_assignment(self):
        owner = guest().model_copy(update={
            "known_location_codes": ["room-a", "empty-room", "room-b"],
            "needs": {"hunger": 0, "thirst": 0.9, "fatigue": 0.9,
                      "recreation": 0.9, "danger": 0},
        })
        rooms = [
            {"id": "room-a", "name": "Own room", "activities": ["rest", "read", "watch_tv", "drink_water"],
             "access_roles": ["guest", "staff"], "setting": "private", "party_code": owner.party_code,
             "sleeping_capacity": 3},
            {"id": "empty-room", "name": "Empty room", "activities": ["rest", "read", "watch_tv", "drink_water"],
             "access_roles": ["guest", "staff"], "setting": "private", "party_code": None,
             "sleeping_capacity": 3},
            {"id": "room-b", "name": "Other room", "activities": ["rest", "read", "watch_tv", "drink_water"],
             "access_roles": ["guest", "staff"], "setting": "private", "party_code": "party-other",
             "sleeping_capacity": 3},
        ]

        options = build_options(owner, rooms)

        self.assertEqual({option.activity_code for option in options
                          if option.target_location_id is None},
                         {"rest", "read", "watch_tv", "drink_water"})
        self.assertNotIn("empty-room", {option.target_location_id for option in options})
        self.assertNotIn("room-b", {option.target_location_id for option in options})

    def test_staff_housekeeping_access_does_not_grant_personal_bedroom_use(self):
        staff = guest().model_copy(update={
            "id": "staff-1", "role": "staff", "party_code": None,
            "known_location_codes": ["room-a"],
        })
        room = {"id": "room-a", "name": "Guest room", "activities": ["rest", "read", "watch_tv", "drink_water"],
                "access_roles": ["guest", "staff"], "setting": "staff_only", "party_code": "party-1",
                "sleeping_capacity": 3}

        options = build_options(staff, [room])

        self.assertFalse(any(isinstance(option, DecisionOption) for option in options))

    def test_staff_room_access_does_not_grant_personal_use_of_guest_room_amenities(self):
        person = guest().model_copy(update={"id": "staff-1", "role": "staff", "party_code": None,
                                            "known_location_codes": ["room-a", "room-b", "lounge", "staff-room"]})

        options = build_options(person, hotel_locations())

        pairs = {(option.activity_code, option.target_location_id) for option in options}
        self.assertNotIn(("watch_tv", None), pairs)
        self.assertNotIn(("read", None), pairs)
        self.assertIn(("read", "staff-room"), pairs)

    def test_an_unknown_location_is_not_an_eligible_opportunity(self):
        person = guest().model_copy(update={"known_location_codes": ["room-a"]})

        options = build_options(person, hotel_locations())

        self.assertNotIn("lounge", {option.target_location_id for option in options})

    def test_known_location_still_requires_separate_role_access(self):
        person = guest().model_copy(update={
            "known_location_codes": ["room-a", "lounge", "staff-room"],
        })

        options = build_options(person, hotel_locations())

        self.assertNotIn("staff-room", {option.target_location_id for option in options})

    def test_known_accessible_location_still_requires_a_current_route(self):
        options = build_options(guest(), hotel_locations(), reachable_location_codes=["room-a"])

        self.assertNotIn("lounge", {option.target_location_id for option in options})

    def test_rest_is_offered_at_the_fatigue_threshold_not_below_it(self):
        locations = hotel_locations()
        below = guest(needs={"hunger": 0.0, "thirst": 0.0, "fatigue": 0.449,
                             "recreation": 0.0, "danger": 0.0})
        at = below.model_copy(update={"needs": {**below.needs, "fatigue": 0.45}})
        above = below.model_copy(update={"needs": {**below.needs, "fatigue": 0.451}})

        self.assertNotIn("rest", {option.activity_code for option in build_options(below, locations)
                                  if isinstance(option, DecisionOption)})
        self.assertIn("rest", {option.activity_code for option in build_options(at, locations)
                               if isinstance(option, DecisionOption)})
        self.assertIn("rest", {option.activity_code for option in build_options(above, locations)
                               if isinstance(option, DecisionOption)})

    def test_sleep_requires_fatigue_and_the_guest_assigned_bedroom(self):
        locations = hotel_locations()
        locations[0]["activities"].append("sleep")
        locations[0]["sleeping_capacity"] = 3
        tired = guest(needs={"hunger": 0.0, "thirst": 0.0, "fatigue": 0.8,
                             "recreation": 0.0, "danger": 0.0})
        rested = tired.model_copy(update={"needs": {**tired.needs, "fatigue": 0.449}})
        unassigned = tired.model_copy(update={"party_code": None, "location_id": "room-unassigned",
                                              "known_location_codes": ["room-unassigned"]})
        unassigned_location = {**locations[0], "id": "room-unassigned", "party_code": None}

        tired_options = build_options(tired, locations)
        rested_options = build_options(rested, locations)
        unassigned_options = build_options(unassigned, [unassigned_location])

        self.assertIn("sleep", {option.activity_code for option in tired_options
                                 if isinstance(option, DecisionOption)})
        self.assertNotIn("sleep", {option.activity_code for option in rested_options
                                    if isinstance(option, DecisionOption)})
        self.assertNotIn("sleep", {option.activity_code for option in unassigned_options
                                    if isinstance(option, DecisionOption)})

    def test_sleep_duration_is_frozen_by_run_person_and_choice_time(self):
        person = guest(needs={"hunger": 0.0, "thirst": 0.0, "fatigue": 0.8,
                              "recreation": 0.0, "danger": 0.0})
        duration = activity_duration_seconds(ActivityName.SLEEP, person, 64_800, 61311)
        repeated = activity_duration_seconds(ActivityName.SLEEP, person, 64_800, 61311)
        other_run = activity_duration_seconds(ActivityName.SLEEP, person, 64_800, 61312)
        other_time = activity_duration_seconds(ActivityName.SLEEP, person, 68_400, 61311)

        self.assertEqual(duration, repeated)
        self.assertNotEqual(duration, other_run)
        self.assertNotEqual(duration, other_time)
        self.assertGreaterEqual(duration, 6 * 3_600)
        self.assertLessEqual(duration, 9 * 3_600)
        locations = hotel_locations()
        locations[0].update(activities=["sleep"], sleeping_capacity=3)
        sleep_option = next(option for option in build_options(person, locations, simulation_time=64_800,
                                                              run_seed=61311)
                            if isinstance(option, DecisionOption) and option.activity_code == "sleep")
        self.assertEqual(sleep_option.estimated_duration_seconds, duration)
        packet = freeze_packet("sleep-request", 64_800, person, locations, [],
                               reachable_location_codes={"room-a", "lounge"}, run_seed=61311)
        packet_sleep = next(option for option in packet.options
                            if isinstance(option, DecisionOption) and option.activity_code == "sleep")
        self.assertEqual(packet_sleep.estimated_duration_seconds, duration)

    def test_shelter_requires_a_real_offering_and_perceived_danger_threshold(self):
        locations = hotel_locations() + [
            {"id": "lobby", "name": "Lobby", "activities": ["shelter"],
             "access_roles": ["guest", "staff"], "setting": "quiet_public"},
        ]
        low_danger = guest(needs={"hunger": 0.0, "thirst": 0.0, "fatigue": 0.0,
                                  "recreation": 0.0, "danger": 0.199})
        low_danger = low_danger.model_copy(update={"known_location_codes": ["room-a", "lounge", "lobby"]})
        at_threshold = low_danger.model_copy(update={"needs": {**low_danger.needs, "danger": 0.2}})

        self.assertNotIn("shelter", {option.activity_code for option in build_options(low_danger, locations)
                                     if isinstance(option, DecisionOption)})
        shelter = [option for option in build_options(at_threshold, locations)
                   if isinstance(option, DecisionOption) and option.activity_code == "shelter"]
        self.assertEqual(len(shelter), 1)
        self.assertIn("danger", shelter[0].reason)
        self.assertIn("0.20", shelter[0].reason)

    def test_due_shift_work_keeps_perceived_danger_shelter_but_suppresses_other_activities(self):
        person = StaffBreakOptionEligibilityTests()._cook(StaffDutyStateName.ON_SHIFT)
        person = PersonState.model_validate({**person.model_dump(),
            "location_id": "lobby",
            "known_location_codes": ["lobby", "kitchen"],
            "needs": {"hunger": 0, "thirst": 0, "fatigue": 0.8,
                      "recreation": 0.8, "danger": 0.2},
            "staff_profile": {**person.staff_profile.model_dump(),
                              "schedule_code": "overnight_cook_early",
                              "shift_code": "overnight", "remaining_shift_seconds": 43_200},
        })
        locations = [
            {"id": "lobby", "name": "Lobby", "activities": ["shelter", "read", "rest"],
             "access_roles": ["staff"], "setting": "quiet_public"},
            {"id": "kitchen", "name": "Kitchen", "activities": [],
             "access_roles": ["staff"], "setting": "staff_only"},
        ]
        work = {"code": "kitchen-task:1", "template_code": "kitchen_preparation",
                "status": "available", "target_location_id": "kitchen",
                "target_location_name": "Kitchen", "owner_person_id": None,
                "travel_seconds": 10, "service_seconds": 1_800, "expires_at": 100_000}

        options = build_options(person, locations, simulation_time=64_800, staff_tasks=[work])

        activities = {option.activity_code for option in options if isinstance(option, DecisionOption)}
        self.assertEqual(activities, {"shelter"})
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.ACCEPT for option in options))

    def test_option_reason_explains_pressure_threshold_and_offering_setting(self):
        person = guest(needs={"hunger": 0.0, "thirst": 0.0, "fatigue": 0.45,
                              "recreation": 0.0, "danger": 0.0})

        option = next(option for option in build_options(person, hotel_locations())
                      if option.activity_code == "rest")

        self.assertIn("fatigue", option.reason)
        self.assertIn("0.45", option.reason)
        self.assertIn("threshold 0.45", option.reason)
        self.assertIn("private", option.reason)

    def test_unknown_activity_names_are_rejected_instead_of_silently_dropped(self):
        for activity in ("hide", "safety", "teleport"):
            with self.subTest(activity=activity), self.assertRaisesRegex(ValueError, activity):
                build_options(guest(), [{"id": "room-a", "name": "Room A", "activities": [activity],
                                         "access_roles": ["guest"], "setting": "private"}])

    def test_unknown_setting_is_rejected_instead_of_silently_dropped(self):
        with self.assertRaisesRegex(ValueError, "mystery"):
            build_options(guest(), [{"id": "room-a", "name": "Room A", "activities": ["read"],
                                     "access_roles": ["guest"], "setting": "mystery"}])

    def test_person_pressure_values_must_use_the_declared_normalized_scale(self):
        with self.assertRaises(ValidationError):
            PersonState(id="guest-2", name="Taylor", role="guest", age=25, gender="female",
                        location_id="room", needs={"hunger": 1.2}, traits={})

    def test_intention_code_must_be_declared_in_the_codex(self):
        with self.assertRaises(ValidationError):
            DecisionOption(id="read", kind="read", activity_code="read", intention_code="unwind",
                           setting="private", reason="recreation pressure", label="Read",
                           estimated_duration_seconds=1_200)

    def test_person_trait_names_must_be_declared_in_the_codex(self):
        with self.assertRaises(ValidationError):
            PersonState(**{**guest().model_dump(), "traits": {"bravery": 0.8}})

    def test_evidence_can_keep_a_typed_json_fact_value(self):
        evidence = EvidenceRecord(owner_id="guest-1", subject_kind="world", subject_id="road",
                                  predicate="status", value={"state": "closed"}, kind="reported",
                                  source="reception", learned_at=-50, effective_at=-60,
                                  source_event_sequence=7)

        self.assertEqual(evidence.value, {"state": "closed"})
        self.assertEqual(evidence.learned_at, -50)
        self.assertEqual(evidence.source_event_sequence, 7)

    def test_evidence_schema_rejects_undeclared_kinds_and_noninteger_time(self):
        evidence = {"owner_id": "guest-1", "subject_kind": "world", "subject_id": "road",
                    "predicate": "status", "value": "closed", "kind": "reported",
                    "source": "reception", "learned_at": 50, "effective_at": 40}

        for field, invalid in (("subject_kind", "person"), ("kind", "heard"),
                               ("learned_at", "50"), ("effective_at", True)):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                EvidenceRecord.model_validate({**evidence, field: invalid})

    def test_knowledge_projection_excludes_future_evidence_and_preserves_time(self):
        evidence = [
            EvidenceRecord(owner_id="guest-1", subject_kind="world", subject_id="road", predicate="status",
                           value="closed", kind="reported", source="manager", learned_at=-600, effective_at=-1200),
            EvidenceRecord(owner_id="guest-2", subject_kind="world", subject_id="road", predicate="status",
                           value="open", kind="reported", source="rumour_8", learned_at=101, effective_at=100),
            EvidenceRecord(owner_id="guest-1", subject_kind="world", subject_id="road", predicate="status",
                           value="closed", kind="reported", source="manager", learned_at=100, effective_at=100,
                           source_event_sequence=17),
            EvidenceRecord(owner_id="guest-1", subject_kind="world", subject_id="road", predicate="status",
                           value="open", kind="reported", source="later_report", learned_at=101, effective_at=100),
        ]

        view = [item.model_dump(mode="json") for item in
                build_packet("request-1", 100, guest(), hotel_locations(), evidence).known_evidence]

        self.assertEqual(view, [
            {"subject_id": "road", "predicate": "status", "value": "closed", "kind": "reported",
             "subject_kind": "world", "source": "manager", "learned_at": -600,
             "effective_at": -1200, "source_event_sequence": None, "corrects_event_sequence": None},
            {"subject_id": "road", "predicate": "status", "value": "closed", "kind": "reported",
             "subject_kind": "world", "source": "manager", "learned_at": 100,
             "effective_at": 100, "source_event_sequence": 17, "corrects_event_sequence": None},
        ])

    def test_knowledge_projection_keeps_the_most_recent_thirty_evidence_rows(self):
        evidence = [EvidenceRecord(
            owner_id="guest-1", subject_kind="event", subject_id=f"event-{time}",
            predicate="occurred", value={"time": time}, kind="experienced", source="memory",
            learned_at=time, effective_at=time,
        ) for time in range(31)]

        view = project_knowledge("guest-1", evidence, as_of=30)

        self.assertEqual(len(view), 30)
        self.assertEqual(view[0].learned_at, 1)
        self.assertEqual(view[-1].learned_at, 30)


class StaffAccommodationAndSleepEligibilityTests(SimpleTestCase):
    def _staff(self, *, duty=StaffDutyStateName.OFF_SHIFT, fatigue=0.8,
               location_id="lobby", personal_room_code=None,
               personal_room_allocation_event_sequence=None, is_asleep=False,
               job_code="cook", title="Cook", department="kitchen",
               schedule_code="day_cook_early", reports_to=None):
        if reports_to is None and job_code == "cook":
            reports_to = {"id": "head-chef", "name": "Chef", "job_code": "head_chef"}
        return PersonState(
            id="staff-cook", name="Casey Cook", role="staff", age=30, gender="female",
            location_id=location_id,
            known_location_codes=["lobby", "reception", "staff-bedroom"],
            personal_room_code=personal_room_code,
            personal_room_allocation_event_sequence=personal_room_allocation_event_sequence,
            is_asleep=is_asleep,
            needs={"hunger": 0.1, "thirst": 0.1, "fatigue": fatigue,
                   "recreation": 0.1, "danger": 0},
            traits={"composure": 0.5, "risk_tolerance": 0.5, "social_preference": 0.5},
            staff_profile={"job_code": job_code, "title": title, "department": department,
                           "reports_to": reports_to,
                           "schedule_code": schedule_code, "shift_code": "day",
                           "duty_state": duty, "remaining_shift_seconds": 0},
        )

    @staticmethod
    def _rooms():
        return [
            {"id": "lobby", "name": "Lobby", "activities": ["rest"],
             "setting": "quiet_public", "access_roles": ["staff"],
             "sleeping_capacity": None},
            {"id": "reception", "name": "Reception", "activities": [],
             "setting": "quiet_public", "access_roles": ["staff"],
             "sleeping_capacity": None},
            {"id": "staff-bedroom", "name": "Staff bedroom", "activities": ["sleep", "rest"],
             "setting": "private", "access_roles": ["staff"],
             "sleeping_capacity": 1, "party_code": None},
        ]

    def test_accommodation_request_requires_policy_knowledge_and_all_current_premises(self):
        staff = self._staff()
        policy = EvidenceRecord(
            owner_id=staff.id, subject_kind=EvidenceSubjectKind.WORLD, subject_id="hotel",
            predicate=EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
            value={"service_location": "reception"}, kind=EvidenceKind.OBSERVED,
            source="staff_accommodation_policy_provided", learned_at=0, effective_at=0,
            source_event_sequence=1,
        )
        packet = build_packet("staff-room-policy", 80_000, staff, self._rooms(), [policy])
        private_only_request = next(
            item for item in packet.options if isinstance(item, StaffAccommodationRequestOption)
        )
        self.assertNotIn("sharing", private_only_request.reason.lower())
        manager_coverage_options = build_options(
            staff, self._rooms(), simulation_time=80_000,
            staff_accommodation_policy_known=True, staff_room_coallocation_enabled=True,
        )
        manager_coverage_request = next(
            item for item in manager_coverage_options
            if isinstance(item, StaffAccommodationRequestOption)
        )
        self.assertIn("sharing", manager_coverage_request.reason.lower())

        cases = (
            ("no policy knowledge", staff, False, {"reception"}),
            ("fatigue below threshold", self._staff(fatigue=0.449), True, {"reception"}),
            ("already allocated", self._staff(personal_room_code="staff-bedroom"), True,
             {"reception"}),
            ("on shift", self._staff(duty=StaffDutyStateName.ON_SHIFT), True, {"reception"}),
            ("no route", staff, True, set()),
        )
        for label, candidate, knows_policy, reachable in cases:
            with self.subTest(label=label):
                options = build_options(candidate, self._rooms(), simulation_time=80_000,
                                        reachable_location_codes=reachable,
                                        staff_accommodation_policy_known=knows_policy)
                self.assertFalse(any(isinstance(item, StaffAccommodationRequestOption)
                                     for item in options))
                if knows_policy and candidate.id != staff.id:
                    records = [policy]
                    packet = freeze_packet(
                        f"staff-room-{label}", 80_000, candidate, self._rooms(), records,
                        reachable_location_codes=reachable,
                    )
                    self.assertFalse(any(isinstance(item, StaffAccommodationRequestOption)
                                         for item in packet.options))

    def test_staff_sleep_requires_own_allocated_room_off_shift_and_fatigue(self):
        rooms = self._rooms()
        staff = self._staff(location_id="staff-bedroom", personal_room_code="staff-bedroom")
        options = build_options(staff, rooms, simulation_time=72_000, run_seed=61311)
        sleep = [item for item in options
                 if isinstance(item, DecisionOption) and item.activity_code == "sleep"]
        self.assertEqual({item.estimated_duration_seconds for item in sleep},
                         {6 * 3_600, 7 * 3_600, 8 * 3_600, 9 * 3_600})
        self.assertTrue(all(72_000 + item.estimated_duration_seconds < 108_000 for item in sleep))

        cases = (
            ("different allocation", self._staff(location_id="staff-bedroom",
                                                  personal_room_code="other-bedroom"), 72_000),
            ("no allocation", self._staff(location_id="staff-bedroom"), 72_000),
            ("on shift", self._staff(location_id="staff-bedroom",
                                      personal_room_code="staff-bedroom",
                                      duty=StaffDutyStateName.ON_SHIFT), 30_000),
            ("not tired", self._staff(location_id="staff-bedroom",
                                       personal_room_code="staff-bedroom", fatigue=0.449), 72_000),
        )
        for label, candidate, at in cases:
            with self.subTest(label=label):
                self.assertFalse(any(isinstance(item, DecisionOption) and item.activity_code == "sleep"
                                     for item in build_options(candidate, rooms,
                                                               simulation_time=at, run_seed=61311)))

    def test_staff_sleep_context_shows_shift_start_sleep_end_and_overlap(self):
        rooms = self._rooms()
        staff = self._staff(location_id="staff-bedroom", personal_room_code="staff-bedroom",
                            job_code="hotel_manager", title="Hotel Manager",
                            department="management", schedule_code="day_manager")
        sleep = [item for item in build_options(staff, rooms, simulation_time=79_200,
                                                run_seed=61311)
                 if isinstance(item, DecisionOption) and item.activity_code == "sleep"]

        by_duration = {item.estimated_duration_seconds: item for item in sleep}
        self.assertEqual(len(by_duration), 4)
        self.assertEqual(len({item.id for item in sleep}), 4)
        for duration, overlap in ((21_600, 0), (25_200, 0), (28_800, 0), (32_400, 3_600)):
            with self.subTest(duration=duration):
                option = by_duration[duration]
                self.assertIn("next scheduled shift runs from simulated second 108000 to 151200",
                              option.reason)
                self.assertIn("the scheduled break is from simulated second 133200 to 136800",
                              option.reason)
                self.assertIn(f"sleep ends at simulated second {79_200 + duration}", option.reason)
                self.assertIn(f"scheduled-work overlap excluding the break is {overlap} seconds",
                              option.reason)
                self.assertIn(f"{duration // 3_600} hours", option.label)

    def test_staff_sleep_overlap_is_clipped_to_the_half_open_shift_interval(self):
        self.assertEqual(_scheduled_work_overlap_seconds(
            79_200, 170_000, 108_000, 151_200, 133_200, 136_800,
        ), 39_600)
        self.assertEqual(_scheduled_work_overlap_seconds(
            43_200, 54_000, 21_600, 64_800, 46_800, 50_400,
        ), 7_200)
        self.assertEqual(_scheduled_work_overlap_seconds(
            151_200, 160_000, 108_000, 151_200, 133_200, 136_800,
        ), 0)

    def test_staff_overnight_break_is_aligned_to_the_shift_day(self):
        break_start, break_end = _staff_break_interval_for_shift(
            StaffScheduleName.OVERNIGHT_DEPUTY, 18 * 3_600,
        )

        self.assertEqual((break_start, break_end), (25 * 3_600, 26 * 3_600))
        self.assertEqual(_scheduled_work_overlap_seconds(
            24 * 3_600, 27 * 3_600, 18 * 3_600, 30 * 3_600, break_start, break_end,
        ), 2 * 3_600)

    def test_staff_sleep_offers_distinct_durations_through_shift_boundary(self):
        staff = self._staff(location_id="staff-bedroom", personal_room_code="staff-bedroom")

        options = [item for item in build_options(
            staff, self._rooms(), simulation_time=79_200, run_seed=61311,
        ) if isinstance(item, DecisionOption) and item.activity_code == "sleep"]

        self.assertEqual(
            {item.estimated_duration_seconds for item in options},
            {6 * 3_600, 7 * 3_600, 8 * 3_600, 9 * 3_600},
        )
        self.assertEqual(len({item.id for item in options}), 4)

    def test_pending_room_offer_replaces_a_second_accommodation_request(self):
        staff = self._staff()
        offer = {"offer_id": "room-offer-1", "owner_id": staff.id,
                 "room_code": "staff-bedroom", "expires_at": 80_900}

        options = build_options(staff, self._rooms(), simulation_time=80_000,
                                staff_accommodation_policy_known=True,
                                staff_room_offer=offer)

        self.assertFalse(any(isinstance(item, StaffAccommodationRequestOption)
                             for item in options))
        self.assertEqual({item.action.value for item in options if item.kind == "staff_room_offer"},
                         {"accept", "decline"})

    def test_rested_staff_outside_their_allocated_room_can_choose_to_release_it(self):
        staff = self._staff(fatigue=0.2, location_id="lobby", personal_room_code="staff-bedroom",
                            personal_room_allocation_event_sequence=17)

        options = build_options(staff, self._rooms(), simulation_time=80_000)

        release_options = [item for item in options if item.kind == "staff_room_release"]
        self.assertEqual(len(release_options), 1)
        self.assertEqual(release_options[0].room_code, "staff-bedroom")
        self.assertEqual(release_options[0].allocation_event_sequence, 17)

    def test_staff_room_release_requires_a_live_grant_and_resting_owner_outside_awake(self):
        cases = (
            ("inside room", self._staff(fatigue=0.2, location_id="staff-bedroom",
                                          personal_room_code="staff-bedroom",
                                          personal_room_allocation_event_sequence=17)),
            ("asleep", self._staff(fatigue=0.2, location_id="lobby",
                                    personal_room_code="staff-bedroom",
                                    personal_room_allocation_event_sequence=17, is_asleep=True)),
            ("fatigue at threshold", self._staff(fatigue=0.45, location_id="lobby",
                                                  personal_room_code="staff-bedroom",
                                                  personal_room_allocation_event_sequence=17)),
            ("no room grant", self._staff(fatigue=0.2, location_id="lobby")),
            ("missing generation", self._staff(fatigue=0.2, location_id="lobby",
                                                personal_room_code="staff-bedroom")),
        )

        for label, staff in cases:
            with self.subTest(label=label):
                options = build_options(staff, self._rooms(), simulation_time=80_000)
                self.assertFalse(any(item.kind == "staff_room_release" for item in options))
