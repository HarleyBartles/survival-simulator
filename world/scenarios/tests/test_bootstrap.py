import json
from copy import deepcopy
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from world import bootstrap
from world.bootstrap import (EVENT, BootstrapChoiceBasisName, BootstrapMealEventName, BootstrapMealWindowName,
                             BootstrapOpportunityName, _initial_history,
                             _person_rng, simulate_bootstrap_day)
from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         ActivityName, IntentionName, PressureName, StaffScheduleName,
                         MealServiceEventName,
                         STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS)
from world.models import (Connection, Location, MealCookSlot, Person, RestaurantTable, Run,
                          StaffRoomSleepingPlace)
from world.scenario import MANAGEMENT_COVERAGE_CONTROL_SCENARIO, create_storm_hotel_run
from world.scenario_contract import (BOOTSTRAP_MEAL_WINDOWS, BOOTSTRAP_RULESET_ID, BOOTSTRAP_START,
                                     BREAKFAST_WINDOW, DINNER_WINDOW, LIVE_START, LUNCH_WINDOW, STORM_START)
from world.pressures import integrate_pressure


def bootstrap_fixture():
    public = {"food": ["restaurant"], "recreation": ["lounge"]}
    traits = {"composure": 0.55, "risk_tolerance": 0.45,
              "patience": 0.6, "social_preference": 0.7}
    profiles = [
        {"code": "guest-1", "name": "Alex Example", "role": "guest", "party_code": "party-1",
         "age": 37, "gender": "nonbinary", "room_code": "room-1", "traits": traits.copy(),
         "known_location_codes": ["room-1", "room-empty", "room-other", "corridor-f1", "lobby",
                                  "restaurant", "lounge"],
         "bootstrap_public_locations": public},
        {"code": "staff-manager", "name": "Casey Example", "role": "staff", "party_code": "",
         "age": 52, "gender": "male", "job_code": "hotel_manager", "schedule_code": "day_manager",
         "post_code": "security-post",
         "known_location_codes": ["security-post", "corridor-f1", "lobby", "restaurant", "lounge", "staff-room"],
         "traits": traits.copy(), "bootstrap_public_locations": public},
        {"code": "staff-1", "name": "Taylor Example", "role": "staff", "party_code": "",
         "age": 42, "gender": "female", "job_code": "security_officer",
         "schedule_code": "day_security", "post_code": "security-post",
         "supervisor_code": "staff-manager",
         "known_location_codes": ["security-post", "corridor-f1", "lobby", "restaurant", "lounge", "staff-room"],
         "traits": traits.copy(), "bootstrap_public_locations": public},
        {"code": "staff-2", "name": "Morgan Example", "role": "staff", "party_code": "",
         "age": 39, "gender": "nonbinary", "job_code": "security_officer",
         "schedule_code": "overnight_security", "post_code": "lobby",
         "supervisor_code": "staff-manager",
         "known_location_codes": ["security-post", "corridor-f1", "lobby", "restaurant", "lounge", "staff-room"],
         "traits": traits.copy(), "bootstrap_public_locations": public},
    ]
    locations = [
        {"code": "room-1", "name": "Room 1", "activities": ["rest", "watch_tv", "read", "drink_water"],
         "capacities": {"rest": 2, "watch_tv": 2, "read": 2, "drink_water": 2},
         "access_roles": ["guest", "staff"],
         "known_to_roles": ["staff"],
         "party_code": "party-1", "setting": "private", "sleeping_capacity": 3},
        {"code": "room-empty", "name": "Empty room", "activities": ["rest", "watch_tv", "read", "drink_water"],
         "capacities": {"rest": 2, "watch_tv": 2, "read": 2, "drink_water": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["staff"],
         "party_code": "", "setting": "private", "sleeping_capacity": 3},
        {"code": "room-other", "name": "Other party room", "activities": ["rest", "watch_tv", "read", "drink_water"],
         "capacities": {"rest": 2, "watch_tv": 2, "read": 2, "drink_water": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["staff"],
         "party_code": "party-other", "setting": "private", "sleeping_capacity": 3},
        {"code": "corridor-f1", "name": "Floor 1 corridor", "activities": ["drink_water"],
         "capacities": {"drink_water": 100},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "quiet_public"},
        {"code": "lobby", "name": "Lobby", "activities": ["read", "drink_water"],
         "capacities": {"read": 2, "drink_water": 100},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "quiet_public"},
        {"code": "restaurant", "name": "Restaurant", "activities": ["eat", "drink_water"],
         "capacities": {"eat": 2, "drink_water": 100},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "dining"},
        {"code": "lounge", "name": "Lounge", "activities": ["drink_water", "watch_tv", "play_games", "read"],
         "capacities": {"drink_water": 2, "watch_tv": 2, "play_games": 2, "read": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "communal"},
        {"code": "security-post", "name": "Security post", "activities": ["drink_water"],
         "capacities": {"drink_water": 12},
         "access_roles": ["staff"], "known_to_roles": ["staff"],
         "party_code": "", "setting": "staff_only"},
        {"code": "staff-room", "name": "Staff room", "activities": ["drink_water"],
         "capacities": {"drink_water": 12}, "access_roles": ["staff"], "known_to_roles": ["staff"],
         "party_code": "", "setting": "staff_only"},
    ]
    pairs = [("room-1", "corridor-f1", 25), ("corridor-f1", "lobby", 30),
             ("lobby", "restaurant", 35), ("lobby", "lounge", 35),
             ("security-post", "corridor-f1", 30), ("staff-room", "corridor-f1", 30)]
    pairs.extend([("room-empty", "corridor-f1", 25), ("room-other", "corridor-f1", 25)])
    connections = [{"origin": origin, "destination": destination, "travel_seconds": seconds}
                   for origin, destination, seconds in pairs]
    connections.extend({"origin": edge["destination"], "destination": edge["origin"],
                        "travel_seconds": edge["travel_seconds"]} for edge in list(connections))
    return profiles, locations, connections


def bootstrap_meal_fixture():
    profiles, locations, connections = bootstrap_fixture()
    profiles.append({"code": "staff-cook", "name": "Jamie Cook", "role": "staff",
                     "party_code": "", "age": 34, "gender": "female", "job_code": "cook",
                     "schedule_code": "day_cook_early", "post_code": "kitchen",
                     "supervisor_code": "staff-manager",
                     "known_location_codes": ["security-post", "staff-room", "kitchen",
                                              "corridor-f1", "lobby"],
                     "bootstrap_public_locations": {"food": ["restaurant"],
                                                    "recreation": ["lounge"]},
                     "traits": {"composure": 0.55, "risk_tolerance": 0.45,
                                "patience": 0.6, "social_preference": 0.7}})
    locations.append({"code": "kitchen", "name": "Kitchen", "activities": ["drink_water"],
                      "capacities": {"drink_water": 12}, "access_roles": ["staff"],
                      "known_to_roles": ["staff"], "party_code": "", "setting": "staff_only"})
    connections.extend([
        {"origin": "staff-room", "destination": "kitchen", "travel_seconds": 20},
        {"origin": "kitchen", "destination": "staff-room", "travel_seconds": 20},
    ])
    return profiles, locations, connections


class HotelBootstrapKnowledgeTests(TestCase):
    def test_post_layout_bootstrap_failure_rolls_back_the_public_constructor(self):
        persisted_models = (Run, RestaurantTable, Location, Connection, StaffRoomSleepingPlace,
                            Person, MealCookSlot)
        before = {model.__name__: model.objects.count() for model in persisted_models}

        with patch("world.scenario._ordered_event_specs",
                   side_effect=RuntimeError("injected after layout and people persistence")):
            with self.assertRaisesRegex(RuntimeError, "after layout and people persistence"):
                create_storm_hotel_run(
                    person_count=112,
                    seed=7316,
                    scenario=MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                    staff_room_count=6,
                    staff_room_time_sharing_enabled=True,
                )

        after = {model.__name__: model.objects.count() for model in persisted_models}
        self.assertEqual(after, before)

    def test_overnight_hydration_does_not_cross_the_six_am_handoff(self):
        initial_history = bootstrap._initial_history

        def force_second_drink_near_handoff(profile, rng, stay_days, events):
            needs = initial_history(profile, rng, stay_days, events)
            if profile["code"] == "staff-cook-3":
                needs[PressureName.THIRST.value] = integrate_pressure(
                    0, PRESSURE_DEFINITIONS[PressureName.THIRST].growth_per_hour, 8_469)
            return needs

        with patch("world.bootstrap._initial_history", side_effect=force_second_drink_near_handoff):
            run = create_storm_hotel_run(person_count=100, seed=12)

        hydration = list(run.events.filter(
            actors__contains=["staff-cook-3"],
            kind=EVENT["ACTIVITY_STARTED"],
            payload__activity_code=ActivityName.DRINK_WATER.value,
        ).order_by("simulation_time"))

        self.assertEqual([event.simulation_time for event in hydration], [6_531, 21_536])
        completions = [run.events.get(
            actors__contains=["staff-cook-3"],
            kind=EVENT["ACTIVITY_COMPLETED"],
            causal_event_sequence=event.sequence,
        ) for event in hydration]
        self.assertEqual([event.simulation_time for event in completions], [6_536, 21_541])
        self.assertTrue(all(event.simulation_time < 6 * 3_600 for event in completions))

    def test_overnight_shift_handoff_stays_at_its_scheduled_time(self):
        run = create_storm_hotel_run(person_count=100, seed=12)
        staff_events = list(run.events.filter(actors__contains=["staff-cook-3"]).order_by("sequence"))
        handoff = next(event for event in staff_events
                       if event.kind == EVENT["STAFF_SHIFT_ENDED"] and event.simulation_time < LIVE_START)

        self.assertEqual(handoff.simulation_time, 6 * 3_600)
        starts = {event.sequence: event for event in staff_events
                  if event.kind == EVENT["ACTIVITY_STARTED"] and event.simulation_time < handoff.simulation_time}
        for completion in (event for event in staff_events
                           if event.kind == EVENT["ACTIVITY_COMPLETED"]
                           and event.causal_event_sequence is not None):
            started = starts.get(completion.causal_event_sequence)
            if started is not None:
                self.assertLessEqual(completion.simulation_time, handoff.simulation_time)

    def test_simultaneous_shift_handoff_records_ends_before_starts(self):
        run = create_storm_hotel_run(person_count=12, seed=20261272)
        transitions = list(run.events.filter(
            simulation_time=6 * 3_600,
            kind__in=(EVENT["STAFF_SHIFT_STARTED"], EVENT["STAFF_SHIFT_ENDED"]),
        ).order_by("sequence"))

        kinds = [event.kind for event in transitions]
        first_start = kinds.index(EVENT["STAFF_SHIFT_STARTED"])
        last_end = max(index for index, kind in enumerate(kinds)
                       if kind == EVENT["STAFF_SHIFT_ENDED"])
        self.assertLess(last_end, first_start)

    def test_carried_in_overnight_staff_do_not_receive_sleep_recovery_while_on_shift(self):
        profiles, _, _ = bootstrap_fixture()
        overnight = next(profile for profile in profiles if profile.get("schedule_code") == "overnight_security")
        day = next(profile for profile in profiles if profile.get("schedule_code") == "day_security")

        def fatigue_at_start(profile):
            events = []
            needs = _initial_history(profile, _person_rng(713, profile["code"]), 0, events)
            wake_at = max(event["time"] for event in events
                          if event["kind"] == EVENT["PRIOR_ROUTINE"]
                          and event["payload"]["activity"] == "wake")
            expected = integrate_pressure(0, PRESSURE_DEFINITIONS["fatigue"].growth_per_hour,
                                          BOOTSTRAP_START - wake_at)
            if profile["schedule_code"] == "day_security":
                expected = integrate_pressure(
                    expected,
                    ACTIVITY_DEFINITIONS[ActivityName.SLEEP].ongoing_effects_per_hour[PressureName.FATIGUE],
                    2 * 3_600,
                )
            return needs["fatigue"], expected

        for profile in (overnight, day):
            with self.subTest(schedule=profile["schedule_code"]):
                actual, expected = fatigue_at_start(profile)
                self.assertEqual(actual, expected)

    def test_overnight_prior_shift_water_history_is_at_the_assigned_post(self):
        profiles, _, _ = bootstrap_fixture()
        overnight = next(profile for profile in profiles
                         if profile.get("schedule_code") == "overnight_security")
        events = []

        _initial_history(overnight, _person_rng(713, overnight["code"]), 0, events)
        prior_water = next(event for event in events
                           if event["kind"] == EVENT["PRIOR_ROUTINE"]
                           and event["payload"]["activity"] == "water")

        self.assertEqual(prior_water["location"], overnight["post_code"])

    def test_storm_exposure_links_storm_and_prior_outside_presence(self):
        run = create_storm_hotel_run(person_count=12, seed=20261272)
        storm = run.events.get(kind="storm_shelter_started")
        exposure = next(event for event in run.events.filter(kind=EVENT["WEATHER_EXPOSURE"])
                        if "staff-cook-3" in event.actors)
        commute = next(event for event in run.events.filter(kind=EVENT["STAFF_COMMUTE_STARTED"])
                       if "staff-cook-3" in event.actors
                       and event.payload.get("reason") == "storm_shelter_before_shift")

        self.assertEqual(exposure.causal_event_sequence, storm.sequence)
        presence_cause = run.events.get(sequence=exposure.payload["presence_cause_event_sequence"])
        self.assertEqual(presence_cause.kind, EVENT["STAFF_OFFSITE_ARRIVAL"])
        self.assertIn("staff-cook-3", presence_cause.actors)
        self.assertEqual(commute.causal_event_sequence, exposure.sequence)

    def test_overnight_roster_is_on_shift_at_midnight_leaves_and_returns_for_the_storm(self):
        profiles, locations, connections = bootstrap_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)
        overnight = next(profile for profile in profiles
                         if profile.get("schedule_code") == "overnight_security")
        events = [event for event in result["events"] if overnight["code"] in event["actors"]]

        in_progress = next(event for event in events if event["kind"] == EVENT["STAFF_SHIFT_IN_PROGRESS"])
        shift_end = next(event for event in events if event["kind"] == EVENT["STAFF_SHIFT_ENDED"])
        offsite_arrival = next(event for event in events
                               if event["kind"] == EVENT["STAFF_OFFSITE_ARRIVAL"])
        rain = next(event for event in events if event["kind"] == EVENT["WEATHER_EXPOSURE"])
        shelter_commute = next(event for event in events
                               if event["kind"] == EVENT["STAFF_COMMUTE_STARTED"]
                               and event["payload"].get("reason") == "storm_shelter_before_shift")
        hotel_arrival = next(event for event in events if event["kind"] == EVENT["STAFF_HOTEL_ARRIVAL"])
        night_shift_start = next(event for event in events
                                 if event["kind"] == EVENT["STAFF_SHIFT_STARTED"]
                                 and event["time"] == LIVE_START)

        self.assertEqual(in_progress["time"], BOOTSTRAP_START)
        self.assertEqual(in_progress["location"], overnight["post_code"])
        self.assertEqual(shift_end["time"], 6 * 3_600)
        self.assertLessEqual(offsite_arrival["time"], 7 * 3_600)
        self.assertEqual(rain["time"], STORM_START)
        self.assertEqual(shelter_commute["time"], STORM_START)
        self.assertEqual(shelter_commute["causal_key"], rain["key"])
        self.assertGreaterEqual(hotel_arrival["time"], STORM_START)
        self.assertLess(hotel_arrival["time"], LIVE_START)
        self.assertEqual(night_shift_start["time"], LIVE_START)
        self.assertTrue(result["people"][overnight["code"]]["conditions"]["wet"])

    def test_staff_bootstrap_timing_uses_each_assigned_shift(self):
        profiles, locations, connections = bootstrap_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        for profile in (item for item in profiles if item["role"] == "staff"):
            with self.subTest(person=profile["code"]):
                schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(profile["schedule_code"])]
                shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
                events = [event for event in result["events"] if profile["code"] in event["actors"]]
                hotel_arrival = next(event for event in events if event["kind"] == EVENT["STAFF_HOTEL_ARRIVAL"])
                meal_choice = next(event for event in events
                                   if event["kind"] == EVENT["CHOICE"]
                                   and event["payload"].get("basis")
                                   == BootstrapChoiceBasisName.PRE_SHIFT_HUNGER.value)
                meal = next((event for event in events
                             if event["kind"] == EVENT["ACTIVITY_COMPLETED"]
                             and event["payload"].get("activity_code") == ActivityName.EAT.value), None)
                post_arrival = next(event for event in events if event["kind"] == EVENT["STAFF_ARRIVED"])
                shift_start = next(event for event in events if event["kind"] == EVENT["STAFF_SHIFT_STARTED"])

                self.assertLessEqual(hotel_arrival["time"], shift.bootstrap_hotel_arrival_window[1])
                self.assertGreaterEqual(hotel_arrival["time"], shift.bootstrap_hotel_arrival_window[0])
                if meal_choice["payload"]["selected"] == BootstrapOpportunityName.PRE_SHIFT_MEAL.value:
                    self.assertIsNotNone(meal)
                    self.assertGreaterEqual(meal["payload"]["meal_time"], shift.bootstrap_meal_window[0])
                    self.assertLessEqual(meal["time"], shift.bootstrap_meal_window[1])
                    self.assertLessEqual(meal["time"], post_arrival["time"])
                else:
                    self.assertIsNone(meal)
                    self.assertTrue(any(event["kind"] == EVENT["ACTIVITY_SKIPPED"]
                                        and event["payload"].get("reason")
                                        == "seeded_hunger_choice_skipped_pre_shift_meal"
                                        for event in events))
                self.assertLessEqual(post_arrival["time"], shift.start_seconds)
                self.assertEqual(shift_start["time"], shift.start_seconds)
                self.assertIsNotNone(post_arrival["causal_key"])
                self.assertEqual(shift_start["causal_key"], post_arrival["key"])
                self.assertEqual(result["people"][profile["code"]]["location_code"], profile["post_code"])
                shift_transition_times = [event["time"] for event in events
                                          if event["kind"] in {EVENT["STAFF_SHIFT_STARTED"],
                                                                EVENT["STAFF_SHIFT_ENDED"]}]
                self.assertNotIn(shift.start_seconds - 1, shift_transition_times)
                if shift.start_seconds == LIVE_START:
                    self.assertNotIn(LIVE_START - 1, shift_transition_times)
                if shift.end_seconds == LIVE_START:
                    shift_end = next(event for event in events
                                     if event["kind"] == EVENT["STAFF_SHIFT_ENDED"])
                    self.assertEqual(shift_end["time"], LIVE_START)
                    self.assertEqual(shift_end["causal_key"], shift_start["key"])
                    self.assertFalse(any(event["kind"] == EVENT["STAFF_COMMUTE_STARTED"]
                                         and event["time"] >= LIVE_START for event in events))

        handoff = [event["kind"] for event in result["events"] if event["time"] == LIVE_START
                   and event["kind"] in {EVENT["STAFF_SHIFT_ENDED"], EVENT["STAFF_SHIFT_STARTED"]}]
        expected_handoff = (
            [EVENT["STAFF_SHIFT_ENDED"] for profile in profiles if profile["role"] == "staff"
             and STAFF_SHIFT_DEFINITIONS[STAFF_SCHEDULE_DEFINITIONS[
                 StaffScheduleName(profile["schedule_code"])].shift].end_seconds == LIVE_START]
            + [EVENT["STAFF_SHIFT_STARTED"] for profile in profiles if profile["role"] == "staff"
               and STAFF_SHIFT_DEFINITIONS[STAFF_SCHEDULE_DEFINITIONS[
                   StaffScheduleName(profile["schedule_code"])].shift].start_seconds == LIVE_START]
        )
        self.assertEqual(handoff, expected_handoff)

    def test_hotel_water_is_offered_only_at_declared_tap_locations(self):
        run = create_storm_hotel_run(person_count=12, seed=61_308)

        locations = list(run.locations.order_by("code"))
        water_activity = ActivityName.DRINK_WATER.value
        expected = {"kitchen", "lounge", "restaurant", "staff-room", "security-post"}
        expected.update(location.code for location in locations if location.code.startswith("room-"))
        offered = {location.code for location in locations if water_activity in location.activities}

        self.assertEqual(offered, expected)
        for location in locations:
            with self.subTest(location=location.code):
                if location.code in expected:
                    self.assertGreaterEqual(location.capacities[water_activity], location.occupant_capacity)
                else:
                    self.assertNotIn(water_activity, location.capacities)

    def test_bootstrap_meal_windows_stop_before_live_dinner_opens(self):
        self.assertEqual(
            BOOTSTRAP_MEAL_WINDOWS,
            (("breakfast", BREAKFAST_WINDOW), ("lunch", LUNCH_WINDOW)),
        )
        self.assertEqual(DINNER_WINDOW[0], LIVE_START)

    def test_guest_meal_events_are_inside_declared_windows(self):
        profiles, locations, connections = bootstrap_meal_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        guest_codes = {profile["code"] for profile in profiles if profile["role"] == "guest"}
        requests = [event for event in result["events"]
                    if event["kind"] == BootstrapMealEventName.REQUESTED.value
                    and event["actors"][0] in guest_codes]
        meals = [event for event in result["events"]
                 if event["kind"] == "bootstrap_activity_completed"
                 and event["payload"].get("activity_code") == "eat"
                 and event["actors"][0] in guest_codes]

        self.assertTrue(meals, "the fixed population should produce eligible day-one guest meals")
        self.assertEqual(len(requests), len(meals))
        meal_duration = ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds
        request_by_key = {event["key"]: event for event in requests}
        completion_by_key = {event["key"]: event for event in result["events"]
                             if event["kind"] == MealServiceEventName.ORDER_READY.value}
        for event in meals:
            request = request_by_key[event["payload"]["meal_request_key"]]
            self.assertTrue(any(start <= request["time"] < end
                                for start, end in (BREAKFAST_WINDOW, LUNCH_WINDOW)),
                            f"guest meal was requested outside breakfast/lunch: {request}")
            self.assertEqual(event["location"], "restaurant")
            self.assertTrue(event["payload"].get("meal_window"))
            self.assertGreaterEqual(event["payload"]["meal_time"], request["time"])
            self.assertIn(request["key"], event["payload"]["preparation_request_keys"])
            self.assertIn(event["payload"]["preparation_completion_key"], completion_by_key)
            self.assertGreaterEqual(event["time"], event["payload"]["meal_time"] + meal_duration)

    def test_daytime_guest_demand_uses_independently_timed_cook_slots(self):
        profiles, locations, connections = bootstrap_meal_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        requests = [event for event in result["events"]
                    if event["kind"] == BootstrapMealEventName.REQUESTED.value]
        assignments = [event for event in result["events"]
                       if event["kind"] == MealServiceEventName.ORDER_ASSIGNED.value]
        starts = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.PREPARATION_STARTED.value]
        completions = [event for event in result["events"]
                       if event["kind"] == MealServiceEventName.ORDER_READY.value]

        self.assertTrue(requests)
        self.assertEqual(len(assignments), len(starts))
        self.assertEqual(len(starts), len(completions))
        ready_by_id = {event["payload"]["preparation_id"]: event for event in completions}
        for start in starts:
            complete = ready_by_id[start["payload"]["preparation_id"]]
            self.assertGreaterEqual(start["time"], 6 * 3_600)
            self.assertLess(complete["time"], LIVE_START)
            self.assertEqual(complete["time"] - start["time"], 900)
            self.assertEqual(start["key"], complete["causal_key"])
        assigned_keys = [event["payload"]["request_id"] for event in assignments]
        self.assertCountEqual(assigned_keys, [request["key"] for request in requests])

    def test_bootstrap_uses_the_run_slot_and_preparation_settings(self):
        profiles, locations, connections = bootstrap_meal_fixture()
        result = simulate_bootstrap_day(
            profiles, locations, connections, seed=713,
            meal_slot_capacity=2, meal_preparation_seconds=600,
        )

        starts = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.PREPARATION_STARTED.value]
        ready = [event for event in result["events"]
                 if event["kind"] == MealServiceEventName.ORDER_READY.value]
        self.assertTrue(starts)
        self.assertEqual(len(starts), len(ready))
        self.assertTrue(all(event["payload"]["duration_seconds"] == 600 for event in starts))
        self.assertTrue(all(1 <= event["payload"]["slot_number"] <= 2
                            for event in starts))

    def test_seeded_daytime_meal_work_replays_and_varies_across_seeds(self):
        profiles, locations, connections = bootstrap_meal_fixture()

        def signature(seed):
            result = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            return [(event["kind"], event["time"], event["actors"], event["payload"])
                    for event in result["events"]
                    if event["kind"] in {BootstrapMealEventName.REQUESTED.value,
                                          MealServiceEventName.ORDER_ASSIGNED.value,
                                          MealServiceEventName.PREPARATION_STARTED.value,
                                          MealServiceEventName.ORDER_READY.value}]

        self.assertEqual(signature(731), signature(731))
        self.assertGreater(len({str(signature(seed)) for seed in range(731, 743)}), 1)

    def test_each_staff_member_makes_a_need_grounded_pre_shift_meal_choice(self):
        profiles, locations, connections = bootstrap_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        for profile in (item for item in profiles if item["role"] == "staff"):
            with self.subTest(person=profile["code"]):
                choice = next(event for event in result["events"]
                              if event["kind"] == EVENT["CHOICE"]
                              and profile["code"] in event["actors"]
                              and event["payload"].get("basis") == BootstrapChoiceBasisName.PRE_SHIFT_HUNGER.value)
                meals = [event for event in result["events"]
                         if event["kind"] == "bootstrap_activity_completed"
                         and event["payload"].get("activity_code") == "eat"
                         and profile["code"] in event["actors"]]
                skipped = [event for event in result["events"]
                           if event["kind"] == EVENT["ACTIVITY_SKIPPED"]
                           and profile["code"] in event["actors"]
                           and event["payload"].get("reason") == "seeded_hunger_choice_skipped_pre_shift_meal"]
                if choice["payload"]["selected"] == BootstrapOpportunityName.PRE_SHIFT_MEAL.value:
                    self.assertEqual(len(meals), 1)
                    self.assertFalse(skipped)
                    meal = meals[0]
                    self.assertEqual(meal["location"], "staff-room")
                    self.assertEqual(meal["payload"]["meal_window"], BootstrapMealWindowName.PRE_SHIFT.value)
                    schedule = STAFF_SCHEDULE_DEFINITIONS[
                        StaffScheduleName(profile["schedule_code"])]
                    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
                    self.assertGreaterEqual(meal["payload"]["meal_time"], shift.bootstrap_meal_window[0])
                    self.assertLessEqual(meal["time"], shift.bootstrap_meal_window[1])
                    self.assertGreaterEqual(choice["payload"]["hunger_pressure"],
                                            choice["payload"]["hunger_threshold"])
                else:
                    self.assertFalse(meals)
                    self.assertEqual(len(skipped), 1)

        shift_hydration = [event for event in result["events"]
                           if event["kind"] == "bootstrap_activity_completed"
                           and event["payload"].get("activity_code") == ActivityName.DRINK_WATER.value
                           and event["location"] == "security-post"
                           and event["time"] < STORM_START]
        self.assertTrue(shift_hydration, "staff at their post should hydrate when thirst reaches its threshold")

    def test_staff_commute_to_hotel_before_pre_shift_meal(self):
        profiles, locations, connections = bootstrap_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)
        staff_code = "staff-1"
        person_events = [event for event in result["events"] if staff_code in event["actors"]]
        commute_kind = EVENT.get("STAFF_COMMUTE_STARTED")
        arrival_kind = EVENT.get("STAFF_HOTEL_ARRIVAL")
        commute = next((event for event in person_events if event["kind"] == commute_kind), None)
        arrival = next((event for event in person_events if event["kind"] == arrival_kind), None)
        self.assertIsNotNone(commute, "bootstrap records staff travel from offsite to the hotel")
        self.assertIsNotNone(arrival, "bootstrap records staff arrival at the hotel")
        if commute is None or arrival is None:
            return
        meal = next((event for event in person_events
                     if event["kind"] == EVENT["ACTIVITY_STARTED"]
                     and event["payload"].get("activity_code") == ActivityName.EAT.value), None)
        shift = next((event for event in person_events if event["kind"] == EVENT["STAFF_ARRIVED"]), None)
        wake = next(event for event in person_events if event["kind"] == EVENT["WOKE"])
        meal_choice = next((event for event in person_events
                            if event["kind"] == EVENT["CHOICE"]
                            and event["payload"].get("basis")
                            == BootstrapChoiceBasisName.PRE_SHIFT_HUNGER.value), None)
        self.assertIsNotNone(shift, "staff arrive at the assigned work post")
        self.assertIsNotNone(meal_choice, "the pre-shift meal opportunity has a recorded seeded choice")
        if shift is None or meal_choice is None:
            return
        hotel_movements = [event for event in person_events
                           if event["kind"] == EVENT["MOVED"]
                           and arrival["time"] <= event["time"] <= shift["time"]]

        self.assertTrue(hotel_movements, "staff physically move from the lobby toward staff areas")
        self.assertLessEqual(commute["time"], arrival["time"])
        self.assertLessEqual(arrival["time"], hotel_movements[0]["time"])
        self.assertEqual(arrival["location"], "lobby")
        self.assertEqual(hotel_movements[0]["payload"]["from"], "lobby")
        self.assertGreater(commute["payload"]["travel_seconds"], 0)
        self.assertEqual(arrival["time"] - commute["time"], commute["payload"]["travel_seconds"])
        self.assertEqual(commute["causal_key"], wake["key"])
        self.assertEqual(arrival["causal_key"], commute["key"])
        self.assertEqual(meal_choice["causal_key"], arrival["key"])
        if meal_choice["payload"]["selected"] == BootstrapOpportunityName.PRE_SHIFT_MEAL.value:
            self.assertIsNotNone(meal, "a selected pre-shift meal is recorded")
            if meal is None:
                return
            self.assertEqual(meal["location"], "staff-room")
            meal_movements = [event for event in hotel_movements if event["time"] <= meal["time"]]
            self.assertTrue(meal_movements)
            self.assertEqual(meal_movements[-1]["payload"]["to"], "staff-room")
            self.assertLess(meal["time"], shift["time"])
            self.assertLessEqual(meal["time"] + ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds,
                                 shift["time"])
        else:
            self.assertIsNone(meal, "a skipped meal is not recorded as completed")

    def test_pre_shift_meal_choice_replays_for_a_seed_and_varies_across_seeds(self):
        profiles, locations, connections = bootstrap_fixture()

        def choices(seed):
            result = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            return [(event["actors"][0], event["payload"]["selected"])
                    for event in result["events"]
                    if event["kind"] == EVENT["CHOICE"]
                    and event["payload"].get("basis") == BootstrapChoiceBasisName.PRE_SHIFT_HUNGER.value]

        first = choices(713)
        self.assertEqual(first, choices(713))
        variants = [choices(seed) for seed in range(713, 725)]
        outcomes = {choice for outcome in variants for _, choice in outcome}
        self.assertEqual(outcomes, {BootstrapOpportunityName.PRE_SHIFT_MEAL.value,
                                    BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value})
        signatures = []
        for seed in range(713, 725):
            result = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            signatures.append(tuple((event["actors"][0], event["time"])
                                    for event in result["events"]
                                    if event["kind"] == EVENT["STAFF_HOTEL_ARRIVAL"]))
        self.assertGreater(len(set(signatures)), 1)

    def test_overnight_staff_can_become_wet_while_commuting_after_storm_start(self):
        profiles, locations, connections = bootstrap_fixture()
        overnight = next(profile for profile in profiles if profile.get("schedule_code") == "overnight_security")
        results = [simulate_bootstrap_day(profiles, locations, connections, seed=seed)
                   for seed in range(713, 721)]

        self.assertTrue(any(result["people"][overnight["code"]]["conditions"]["wet"]
                            for result in results))
        for result in results:
            person = result["people"][overnight["code"]]
            self.assertEqual(person["location_code"], "lobby")
            exposed = any(event["kind"] == EVENT["WEATHER_EXPOSURE"]
                          and overnight["code"] in event["actors"]
                          for event in result["events"])
            self.assertEqual(person["conditions"]["wet"], exposed)

    def test_meal_and_water_records_drive_handoff_pressures(self):
        profiles, locations, connections = bootstrap_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        activity_effects = {
            ActivityName.EAT.value: ("hunger", ACTIVITY_DEFINITIONS[ActivityName.EAT].effect[
                PressureName.HUNGER]),
            ActivityName.DRINK_WATER.value: ("thirst", ACTIVITY_DEFINITIONS[ActivityName.DRINK_WATER].effect[
                PressureName.THIRST]),
        }
        for activity_code, (need_name, effect) in activity_effects.items():
            events_by_person = {}
            for event in result["events"]:
                if (event["kind"] == "bootstrap_activity_completed"
                        and event["payload"].get("activity_code") == activity_code):
                    events_by_person[event["actors"][0]] = event
            self.assertTrue(events_by_person, f"no recorded {activity_code} completion found")
            event_keys = {event["key"] for event in result["events"]}
            for person_code, event in events_by_person.items():
                with self.subTest(activity=activity_code, person=person_code):
                    reference_key = ("last_meal_reference" if activity_code == "eat"
                                     else "last_water_reference")
                    self.assertIn(event["payload"][reference_key], event_keys)
                    self.assertLessEqual(event["payload"]["needs_before"][need_name], 1.0)
                    self.assertAlmostEqual(event["payload"]["needs_after"][need_name],
                                           max(0.0, event["payload"]["needs_before"][need_name] + effect))
                    final_value = result["people"][person_code]["needs"][need_name]
                    growth_per_hour = PRESSURE_DEFINITIONS[need_name].growth_per_hour
                    expected = event["payload"]["needs_after"][need_name]
                    if growth_per_hour:
                        expected = integrate_pressure(expected, growth_per_hour, LIVE_START - event["time"])
                    self.assertAlmostEqual(final_value, expected, places=9)

    def test_full_hunger_drops_below_decision_threshold_after_one_meal(self):
        definition = ACTIVITY_DEFINITIONS[ActivityName.EAT]
        threshold = PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at

        hunger_after_meal = 1.0 + definition.effect[PressureName.HUNGER]

        self.assertLess(hunger_after_meal, threshold)

    def test_removing_day_one_meals_reproduces_higher_handoff_hunger(self):
        profiles, locations, connections = bootstrap_meal_fixture()
        result = simulate_bootstrap_day(profiles, locations, connections, seed=713)

        profile_by_code = {profile["code"]: profile for profile in profiles}
        day_one_meal_people = {
            event["actors"][0]
            for event in result["events"]
            if event["kind"] == "bootstrap_activity_completed"
            and event["payload"].get("activity_code") == ActivityName.EAT.value
            and "needs_before" in event["payload"]
            and event["payload"].get("meal_window")
            and profile_by_code[event["actors"][0]]["role"] == "guest"
        }
        self.assertTrue(day_one_meal_people)
        person_id = min(day_one_meal_people)
        prior_meal = max(
            (event for event in result["events"]
             if event["actors"] == [person_id]
             and event["payload"].get("source") == "compressed_seeded_daily_routine"
             and event["payload"].get("activity") == "meal"),
            key=lambda event: event["time"],
        )
        initial_hunger = integrate_pressure(
            0,
            PRESSURE_DEFINITIONS[PressureName.HUNGER].growth_per_hour,
            BOOTSTRAP_START - prior_meal["time"],
        )
        no_day_one_meals = integrate_pressure(
            initial_hunger,
            PRESSURE_DEFINITIONS[PressureName.HUNGER].growth_per_hour,
            LIVE_START - BOOTSTRAP_START,
        )
        handoff_hunger = result["people"][person_id]["needs"]["hunger"]

        self.assertGreater(no_day_one_meals, handoff_hunger)

    def test_meal_history_replays_and_varies_by_seed(self):
        profiles, locations, connections = bootstrap_fixture()

        def meals(seed):
            result = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            return [(event["actors"][0], event["time"], event["location"],
                     event["payload"].get("meal_window"))
                    for event in result["events"]
                    if event["kind"] == "bootstrap_activity_completed"
                    and event["payload"].get("activity_code") == "eat"]

        first = meals(713)
        replay = meals(713)
        variant = meals(714)

        self.assertTrue(first)
        self.assertEqual(first, replay)
        self.assertNotEqual(first, variant)

    def test_guest_outside_during_meal_window_does_not_eat_at_hotel(self):
        profiles, locations, connections = bootstrap_fixture()
        guest_code = next(profile["code"] for profile in profiles if profile["role"] == "guest")
        outside_window = None
        result = None
        for seed in range(24):
            candidate = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            outing = next((event for event in candidate["events"]
                           if event["kind"] == "guest_day_outing_started"
                           and guest_code in event["actors"]
                           and event["time"] < LUNCH_WINDOW[1]
                           and event["payload"]["planned_return_at"] > LUNCH_WINDOW[0]), None)
            if outing is not None:
                outside_window = outing
                result = candidate
                break

        self.assertIsNotNone(outside_window, "the fixed seed range should include an outing overlapping lunch")
        return_at = outside_window["payload"]["planned_return_at"]
        hotel_meals = [event for event in result["events"]
                       if event["kind"] == "bootstrap_activity_completed"
                       and event["payload"].get("activity_code") == ActivityName.EAT.value
                       and event["location"] == "restaurant"
                       and guest_code in event["actors"]
                       and outside_window["time"] <= event["time"] < return_at]

        self.assertFalse(hotel_meals)

    def test_offsite_guest_meals_are_need_grounded_and_stay_off_hotel_map(self):
        profiles, locations, connections = bootstrap_fixture()
        meal_records = []
        offsite_choices = []
        for seed in range(48):
            result = simulate_bootstrap_day(profiles, locations, connections, seed=seed)
            event_keys = {event["key"] for event in result["events"]}
            offsite_choices.extend((event, result["people"], result["events"])
                                   for event in result["events"]
                                   if event["kind"] == EVENT["CHOICE"]
                                   and event["payload"].get("basis")
                                   == "offsite_meal_need_pressure_seeded_choice")
            meal_records.extend((event, event_keys, result["events"]) for event in result["events"]
                                if event["kind"] == "bootstrap_activity_completed"
                                and event["payload"].get("activity_code") == ActivityName.EAT.value
                                and event["payload"].get("location_code") == "offsite")

        self.assertTrue(meal_records, "the fixed seed range should include need-driven offsite meals")
        meal_duration = ACTIVITY_DEFINITIONS[ActivityName.EAT].duration_seconds
        hunger_threshold = PRESSURE_DEFINITIONS["hunger"].offers_at
        for event, event_keys, events in meal_records:
            self.assertIsNone(event["location"])
            self.assertGreaterEqual(event["payload"]["needs_before"]["hunger"], hunger_threshold)
            self.assertTrue(any(start <= event["payload"]["meal_time"]
                                and event["payload"]["meal_time"] + meal_duration <= end
                                for start, end in (BREAKFAST_WINDOW, LUNCH_WINDOW)))
            self.assertIn(event["causal_key"], event_keys,
                          "completed offsite meal refers to its recorded activity start")
            event_by_key = {item["key"]: item for item in events}
            activity_start = event_by_key[event["causal_key"]]
            meal_choice = event_by_key[activity_start["causal_key"]]
            self.assertEqual(activity_start["kind"], EVENT["ACTIVITY_STARTED"])
            self.assertEqual(activity_start["payload"]["activity_code"], ActivityName.EAT.value)
            self.assertEqual(meal_choice["kind"], EVENT["CHOICE"])
            self.assertEqual(meal_choice["payload"]["selected"], BootstrapOpportunityName.OFFSITE_MEAL.value)

        call_paths = set()
        for choice, people, events in offsite_choices:
            event_by_key = {event["key"]: event for event in events}
            person_code = choice["actors"][0]
            person = people[person_code]

            def ancestor_keys(event):
                ancestors = set()
                cause_key = event.get("causal_key")
                while cause_key is not None and cause_key not in ancestors:
                    ancestors.add(cause_key)
                    cause = event_by_key.get(cause_key)
                    cause_key = cause.get("causal_key") if cause is not None else None
                return ancestors

            if person["bootstrap_mode"] == "same_day_checkin":
                wake_keys = {event["key"] for event in events
                             if event["kind"] == EVENT["WOKE"] and person_code in event["actors"]}
                self.assertTrue(wake_keys.intersection(ancestor_keys(choice)),
                                "same-day offsite choice retains its wake decision chain")
                checkin = next(event for event in events
                               if event["kind"] == EVENT["CHECKIN_STARTED"]
                               and person_code in event["actors"])
                self.assertIn(choice["key"], ancestor_keys(checkin),
                              "same-day check-in retains each offsite meal choice in its causal chain")
                call_paths.add("same_day_checkin")
            else:
                outing = next(event for event in events
                              if event["kind"] == EVENT["OUTING_STARTED"]
                              and person_code in event["actors"])
                self.assertIn(outing["key"], ancestor_keys(choice),
                              "offsite meal choice retains the resident's outing-start cause")
                call_paths.add("resident_day_outing")

        self.assertEqual(call_paths, {"same_day_checkin", "resident_day_outing"})

    def test_new_runs_get_fresh_seeds_and_explicit_seed_can_replay(self):
        def create(seed=None):
            body = {"provider": "scripted", "person_count": 12}
            if seed is not None:
                body["seed"] = seed
            return self.client.post(reverse("runs:list"), data=json.dumps(body),
                                    content_type="application/json").json()

        first = create()
        second = create()
        replay_a = create(321)
        replay_b = create(321)

        self.assertNotEqual(first["seed"], second["seed"])
        self.assertEqual(replay_a["seed"], replay_b["seed"])
        self.assertEqual(replay_a["seed"], 321)
        self.assertEqual(replay_a["bootstrap_ruleset"], BOOTSTRAP_RULESET_ID)

    def test_seed_reproduces_bootstrap_while_a_different_seed_changes_it(self):
        first = create_storm_hotel_run(person_count=12, seed=71)
        replay = create_storm_hotel_run(person_count=12, seed=71)
        variant = create_storm_hotel_run(person_count=12, seed=72)

        def signature(run):
            return list(run.people.order_by("code").values_list(
                "code", "name", "party_code", "age", "gender", "conditions",
                "hunger", "thirst", "fatigue", "recreation"))

        self.assertEqual(signature(first), signature(replay))
        self.assertNotEqual(signature(first), signature(variant))

    def test_display_name_changes_do_not_perturb_bootstrap_choices_or_history(self):
        profiles, locations, connections = bootstrap_fixture()
        baseline = simulate_bootstrap_day(profiles, locations, connections, seed=713)
        renamed_profiles = deepcopy(profiles)
        renamed_profiles[0]["name"] = "Morgan Differentname"
        renamed = simulate_bootstrap_day(renamed_profiles, locations, connections, seed=713)

        self.assertEqual(baseline["events"], renamed["events"])
        self.assertTrue(any(event["kind"] == "bootstrap_choice_made"
                            and event["payload"].get("eligible_pairs") for event in baseline["events"]))
        for event in baseline["events"]:
            if event["kind"] != "bootstrap_choice_made" or not event["payload"].get("eligible_pairs"):
                continue
            for option in event["payload"]["eligible_pairs"]:
                self.assertNotIn(option.get("target_location_id"), {"room-empty", "room-other"})
        for code, original in baseline["people"].items():
            original = original.copy()
            changed = renamed["people"][code].copy()
            original.pop("name")
            changed.pop("name")
            self.assertEqual(original, changed)

    def test_storm_start_and_live_start_are_fixed_across_seeds(self):
        first = create_storm_hotel_run(person_count=12, seed=17)
        second = create_storm_hotel_run(person_count=12, seed=29)

        for run in (first, second):
            self.assertEqual(run.simulation_time, 18 * 60 * 60)
            storm = run.events.get(kind="storm_shelter_started")
            started = run.events.get(kind="simulation_started")
            self.assertEqual(storm.simulation_time, 16 * 60 * 60)
            self.assertEqual(started.simulation_time, 18 * 60 * 60)

    def test_bootstrap_simulates_distinct_guest_history_and_day_choices(self):
        run = create_storm_hotel_run(person_count=100, seed=61308)
        events = list(run.events.order_by("sequence"))
        kinds = {event.kind for event in events}

        self.assertIn("guest_stay_started", kinds)
        self.assertIn("bootstrap_choice_made", kinds)
        self.assertIn("bootstrap_activity_completed", kinds)
        self.assertIn("guest_day_outing_started", kinds)
        self.assertIn("guest_checkin_completed", kinds)
        self.assertTrue(any(event.simulation_time < 0 for event in events))

        choices = [event for event in events if event.kind == "bootstrap_choice_made"]
        self.assertTrue(choices)
        party_by_person = dict(run.people.values_list("code", "party_code"))
        bedroom_by_code = dict(run.locations.filter(sleeping_capacity__isnull=False)
                               .values_list("code", "party_code"))
        for event in choices:
            payload = event.payload
            if "eligible_pairs" in payload:
                owner_party = party_by_person[event.actors[0]]
                for option in payload["eligible_pairs"]:
                    target = option.get("target_location_id")
                    if target in bedroom_by_code:
                        self.assertTrue(owner_party)
                        self.assertEqual(bedroom_by_code[target], owner_party)
            if "selected_bootstrap_opportunity" in payload:
                opportunity = payload["selected_bootstrap_opportunity"]
                self.assertEqual(payload["selected"], BootstrapOpportunityName.DAY_OUTING.value)
                self.assertNotIn("activity_code", payload)
                if opportunity["intention_code"] is not None:
                    self.assertEqual(opportunity["intention_code"], IntentionName.RECREATION.value)
                    self.assertGreaterEqual(opportunity["recreation_pressure"],
                                            opportunity["recreation_threshold"])
                else:
                    self.assertLess(opportunity["recreation_pressure"], opportunity["recreation_threshold"])
                continue
            selected = next(item for item in payload["eligible_pairs"] if item["id"] == payload["selected"])
            self.assertEqual(payload["intention_code"], selected["intention_code"])
            self.assertEqual(payload["activity_code"], selected["activity_code"])
            self.assertTrue(payload["eligible_pairs"])
            if selected["activity_code"] is None:
                self.assertIsNone(selected["intention_code"])
                self.assertEqual(payload["selected"], BootstrapOpportunityName.SKIP_OFFSITE_MEAL.value)
                continue
            activity = ActivityName(selected["activity_code"])
            intention = IntentionName(selected["intention_code"])
            self.assertEqual(INTENTION_DEFINITIONS[intention].pressure,
                             ACTIVITY_DEFINITIONS[activity].pressure)

        guests = list(run.people.filter(role="guest").select_related("location"))
        self.assertGreater(len({person.location.code for person in guests}), 3)
        self.assertTrue(any(event.payload.get("nights_before_day_one", 0) > 1
                            for event in events if event.kind == "guest_stay_started"))
        for event in events:
            if event.causal_event_sequence is not None:
                self.assertLess(
                    event.causal_event_sequence, event.sequence,
                    msg=(f"causal event must precede child: child={event.sequence}:{event.kind} "
                         f"at {event.simulation_time}, cause={event.causal_event_sequence}:"
                         f"{run.events.get(sequence=event.causal_event_sequence).kind}"),
                )
        for person in run.people.all():
            if person.intention:
                intention = INTENTION_DEFINITIONS[IntentionName(person.intention)]
                pressure = getattr(person, PRESSURE_DEFINITIONS[intention.pressure].model_field)
                self.assertGreaterEqual(pressure, PRESSURE_DEFINITIONS[intention.pressure].offers_at)

    def test_rain_exposure_causes_wetness_and_everyone_is_at_hotel_at_start(self):
        for seed in (19, 83, 61308):
            run = create_storm_hotel_run(person_count=100, seed=seed)
            exposed_codes = {
                code for event in run.events.filter(kind="person_exposed_to_storm_rain")
                for code in event.actors
            }
            exposure_events = list(run.events.filter(kind="person_exposed_to_storm_rain"))
            self.assertTrue(all(event.simulation_time == 16 * 60 * 60 for event in exposure_events))
            self.assertEqual(exposed_codes, {
                person.code for person in run.people.all() if person.conditions.get("wet", False)
            })
            event_by_sequence = {event.sequence: event for event in run.events.all()}
            exposure_causes = [event_by_sequence[event.causal_event_sequence].kind
                               for event in exposure_events]
            presence_causes = [event_by_sequence[event.payload["presence_cause_event_sequence"]].kind
                               for event in exposure_events]
            self.assertTrue(all(cause == "storm_shelter_started" for cause in exposure_causes),
                            exposure_causes)
            self.assertTrue(all(cause in {
                "guest_checkin_scheduled", "guest_day_outing_started", "guest_travel_to_hotel_started",
                "staff_shift_scheduled", "staff_commute_started", "staff_arrived_offsite_after_shift",
            } for cause in presence_causes), presence_causes)
            max_floor = run.locations.order_by("-floor").values_list("floor", flat=True).first()
            for person in run.people.select_related("location"):
                if person.conditions.get("wet", False):
                    self.assertIn(person.code, exposed_codes)
                self.assertGreaterEqual(person.location.floor, 0)
                self.assertLessEqual(person.location.floor, max_floor)
            self.assertTrue(exposed_codes)

    def test_same_seed_replays_bootstrap_events_and_state(self):
        first = create_storm_hotel_run(person_count=30, seed=9401)
        replay = create_storm_hotel_run(person_count=30, seed=9401)

        def state(run):
            people = list(run.people.order_by("code").values_list(
                "code", "location__code", "conditions", "hunger", "thirst", "fatigue", "recreation",
                "intention"))
            events = list(run.events.order_by("sequence").values_list(
                "simulation_time", "kind", "actors", "causal_event_sequence", "payload"))
            return people, events

        self.assertEqual(state(first), state(replay))

    def test_manager_receives_road_report_then_staff_learn_it_from_him(self):
        created = self.client.post(reverse("runs:list"), data=json.dumps({"provider": "scripted",
                                                                           "seed": 20261272}),
                                   content_type="application/json")
        run_id = created.json()["id"]
        run = created.json()
        run_record = Run.objects.get(pk=run_id)
        staff = [person for person in run["people"] if person["role"] == "staff"]
        manager = next(person for person in staff
                       if person["staff_profile"]["job_code"] == "hotel_manager")
        receptionist = next(person for person in staff
                            if person["staff_profile"]["job_code"] == "receptionist")
        guest = next(person for person in run["people"] if person["role"] == "guest")
        briefing_recipients = next(event for event in run["events"]
                                   if event["kind"] == "manager_shared_road_closure_internally")[
                                       "payload"]["recipients"]
        briefing = run_record.events.get(kind="manager_shared_road_closure_internally")
        arrival_times = {event.actors[0]: event.simulation_time
                         for event in run_record.events.filter(kind=EVENT["STAFF_HOTEL_ARRIVAL"])}
        self.assertEqual(len(staff), 11)
        self.assertEqual(len(briefing_recipients), 10)
        self.assertEqual(set(briefing_recipients),
                         {person["id"] for person in staff if person["id"] != manager["id"]})
        self.assertTrue(all(arrival_times[recipient] <= briefing.simulation_time
                            for recipient in briefing_recipients))

        manager_view = self.client.get(reverse("people:detail", args=[run_id, manager["id"]])).json()
        receptionist_view = self.client.get(reverse("people:detail", args=[run_id, receptionist["id"]])).json()
        guest_view = self.client.get(reverse("people:detail", args=[run_id, guest["id"]])).json()
        manager_report = next(item for item in manager_view["known_evidence"] if item["subject_id"] == "road")
        staff_report = next(item for item in receptionist_view["known_evidence"] if item["subject_id"] == "road")

        self.assertEqual(manager_report["value"], "closed")
        self.assertEqual(manager_report["source"], "weather_service_update")
        self.assertEqual(manager_report["learned_at"], 16 * 60 * 60)
        self.assertEqual(staff_report["value"], "closed")
        self.assertEqual(staff_report["source"], "manager_internal_briefing")
        self.assertGreater(staff_report["learned_at"], manager_report["learned_at"])
        self.assertFalse(any(item["subject_id"] == "road" for item in guest_view["known_evidence"]))
        for person in staff:
            detail = self.client.get(reverse("people:detail", args=[run_id, person["id"]])).json()
            road_claims = [item for item in detail["known_evidence"] if item["subject_id"] == "road"]
            self.assertEqual(len(road_claims), 1, person["id"])
            expected_source = ("weather_service_update" if person["id"] == manager["id"]
                               else "manager_internal_briefing")
            self.assertEqual(road_claims[0]["source"], expected_source, person["id"])

        report = next(event for event in run["events"] if event["kind"] == "road_closure_report_received")
        self.assertEqual(report["time"], manager_report["learned_at"])
        self.assertEqual(briefing.causal_event_sequence, report["sequence"])

    def test_no_kitchen_task_is_scheduled_before_live_meal_demand_exists(self):
        run = create_storm_hotel_run(person_count=12, seed=20261275)

        self.assertFalse(run.events.filter(
            kind="staff_task_available", simulation_time=LIVE_START,
            payload__task_code="kitchen_preparation",
        ).exists())
        self.assertFalse(run.meal_requests.exists())

    def test_full_hotel_bootstrap_fulfills_seeded_daytime_meal_demand_before_handoff(self):
        run = create_storm_hotel_run(person_count=100, seed=20261276)
        events = list(run.events.order_by("sequence"))
        meal_requests = [event for event in events
                         if event.kind == BootstrapMealEventName.REQUESTED.value]
        cook_completions = [event for event in events
                            if event.kind == MealServiceEventName.ORDER_READY.value]
        assigned_orders = [event for event in events
                           if event.kind == MealServiceEventName.ORDER_ASSIGNED.value]
        fulfilled_request_sequences = [event.payload["request_event_sequence"]
                                       for event in cook_completions]
        guest_codes = set(run.people.filter(role="guest").values_list("code", flat=True))
        guest_meals = [event for event in events
                       if event.kind == EVENT["ACTIVITY_COMPLETED"]
                       and event.payload.get("activity_code") == ActivityName.EAT.value
                       and event.actors[0] in guest_codes
                       and event.payload.get("preparation_completion_event_sequence") is not None]

        self.assertTrue(meal_requests)
        missing_request_sequences = sorted(
            {event.sequence for event in meal_requests} - set(fulfilled_request_sequences)
        )
        missing_request_details = {}
        for sequence in missing_request_sequences:
            request = next(event for event in meal_requests if event.sequence == sequence)
            relevant_events = [event for event in events
                               if event.kind in (MealServiceEventName.ORDER_ASSIGNED.value,
                                                 MealServiceEventName.PREPARATION_STARTED.value,
                                                 MealServiceEventName.ORDER_READY.value)
                               and (event.payload.get("request_event_sequence") == sequence
                                    or event.causal_event_sequence == sequence)]
            missing_request_details[sequence] = {
                "request_time": request.simulation_time,
                "request_actors": request.actors,
                "request_cause": request.causal_event_sequence,
                "request_payload": request.payload,
                "events": [{"sequence": event.sequence, "kind": event.kind,
                            "time": event.simulation_time, "actors": event.actors,
                            "payload": event.payload} for event in relevant_events],
            }
        self.assertCountEqual(fulfilled_request_sequences,
                              [event.sequence for event in meal_requests],
                              msg=f"unfulfilled seeded meal requests: {missing_request_details}")
        self.assertCountEqual([event.payload["request_event_sequence"]
                               for event in assigned_orders],
                              [event.sequence for event in meal_requests])
        self.assertEqual(len(guest_meals), len(meal_requests))
        for event in guest_meals:
            cause = next(item for item in events if item.sequence == event.causal_event_sequence)
            self.assertEqual(cause.kind, MealServiceEventName.ORDER_READY.value)
            self.assertEqual(event.payload["preparation_completion_event_sequence"], cause.sequence)
            self.assertLess(event.simulation_time, LIVE_START)
        self.assertTrue(all(event.simulation_time < LIVE_START for event in cook_completions))
