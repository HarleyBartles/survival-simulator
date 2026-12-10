import json
from copy import deepcopy

from django.test import TestCase
from django.urls import reverse

from world.bootstrap import BootstrapOpportunityName, simulate_bootstrap_day
from world.codex import (ACTIVITY_DEFINITIONS, INTENTION_DEFINITIONS, PRESSURE_DEFINITIONS,
                         ActivityName, IntentionName)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import BOOTSTRAP_RULESET_ID


def bootstrap_fixture():
    public = {"food": ["restaurant"], "recreation": ["lounge"]}
    traits = {"composure": 0.55, "risk_tolerance": 0.45,
              "patience": 0.6, "social_preference": 0.7}
    profiles = [
        {"code": "guest-1", "name": "Alex Example", "role": "guest", "party_code": "party-1",
         "age": 37, "gender": "nonbinary", "room_code": "room-1", "traits": traits.copy(),
         "known_location_codes": ["room-1", "corridor-f1", "lobby", "restaurant", "lounge"],
         "bootstrap_public_locations": public},
        {"code": "staff-manager", "name": "Casey Example", "role": "staff", "party_code": "",
         "age": 52, "gender": "male", "job_code": "hotel_manager", "post_code": "security-post",
         "known_location_codes": ["security-post", "corridor-f1", "lobby", "restaurant", "lounge"],
         "traits": traits.copy(), "bootstrap_public_locations": public},
        {"code": "staff-1", "name": "Taylor Example", "role": "staff", "party_code": "",
         "age": 42, "gender": "female", "job_code": "security_officer", "post_code": "security-post",
         "supervisor_code": "staff-manager",
         "known_location_codes": ["security-post", "corridor-f1", "lobby", "restaurant", "lounge"],
         "traits": traits.copy(), "bootstrap_public_locations": public},
    ]
    locations = [
        {"code": "room-1", "name": "Room 1", "activities": ["rest", "watch_tv", "read"],
         "capacities": {"rest": 2, "watch_tv": 2, "read": 2}, "access_roles": ["guest", "staff"],
         "known_to_roles": ["staff"],
         "party_code": "party-1", "setting": "private"},
        {"code": "corridor-f1", "name": "Floor 1 corridor", "activities": [], "capacities": {},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "quiet_public"},
        {"code": "lobby", "name": "Lobby", "activities": ["read"], "capacities": {"read": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "quiet_public"},
        {"code": "restaurant", "name": "Restaurant", "activities": ["eat"], "capacities": {"eat": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "dining"},
        {"code": "lounge", "name": "Lounge", "activities": ["drink_water", "watch_tv", "play_games", "read"],
         "capacities": {"drink_water": 2, "watch_tv": 2, "play_games": 2, "read": 2},
         "access_roles": ["guest", "staff"], "known_to_roles": ["guest", "staff"],
         "party_code": "", "setting": "communal"},
        {"code": "security-post", "name": "Security post", "activities": [], "capacities": {},
         "access_roles": ["staff"], "known_to_roles": ["staff"],
         "party_code": "", "setting": "staff_only"},
    ]
    pairs = [("room-1", "corridor-f1", 25), ("corridor-f1", "lobby", 30),
             ("lobby", "restaurant", 35), ("lobby", "lounge", 35),
             ("security-post", "corridor-f1", 30)]
    connections = [{"origin": origin, "destination": destination, "travel_seconds": seconds}
                   for origin, destination, seconds in pairs]
    connections.extend({"origin": edge["destination"], "destination": edge["origin"],
                        "travel_seconds": edge["travel_seconds"]} for edge in list(connections))
    return profiles, locations, connections


class HotelBootstrapKnowledgeTests(TestCase):
    def test_hotel_water_is_offered_at_each_interior_location(self):
        run = create_storm_hotel_run(person_count=12, seed=61_308)

        locations = list(run.locations.order_by("code"))

        self.assertGreater(len(locations), 0)
        for location in locations:
            with self.subTest(location=location.code):
                self.assertIn("drink_water", location.activities)
                self.assertGreaterEqual(location.capacities["drink_water"], location.occupant_capacity)

    def test_new_runs_get_fresh_seeds_and_explicit_seed_can_replay(self):
        def create(seed=None):
            body = {"provider": "scripted", "person_count": 12}
            if seed is not None:
                body["seed"] = seed
            return self.client.post(reverse("run-list"), data=json.dumps(body),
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
        for event in choices:
            payload = event.payload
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
                self.assertLess(event.causal_event_sequence, event.sequence)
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
            event_kinds = dict(run.events.values_list("sequence", "kind"))
            exposure_causes = [event_kinds[event.causal_event_sequence] for event in exposure_events]
            self.assertTrue(all(cause in {
                "guest_checkin_scheduled", "guest_day_outing_started", "guest_travel_to_hotel_started",
            } for cause in exposure_causes), exposure_causes)
            for person in run.people.select_related("location"):
                if person.conditions.get("wet", False):
                    self.assertIn(person.code, exposed_codes)
                self.assertGreaterEqual(person.location.floor, 0)
                self.assertLessEqual(person.location.floor, 2)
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
        created = self.client.post(reverse("run-list"), data=json.dumps({"provider": "scripted"}),
                                   content_type="application/json")
        run_id = created.json()["id"]
        run = created.json()
        staff = [person for person in run["people"] if person["role"] == "staff"]
        manager = next(person for person in staff
                       if person["staff_profile"]["job_code"] == "hotel_manager")
        receptionist = next(person for person in staff
                            if person["staff_profile"]["job_code"] == "receptionist")
        guest = next(person for person in run["people"] if person["role"] == "guest")
        briefing_recipients = next(event for event in run["events"]
                                   if event["kind"] == "manager_shared_road_closure_internally")[
                                       "payload"]["recipients"]
        self.assertEqual(len(staff), 11)
        self.assertEqual(len(briefing_recipients), 10)
        self.assertEqual(set(briefing_recipients),
                         {person["id"] for person in staff if person["id"] != manager["id"]})

        manager_view = self.client.get(reverse("person-detail", args=[run_id, manager["id"]])).json()
        receptionist_view = self.client.get(reverse("person-detail", args=[run_id, receptionist["id"]])).json()
        guest_view = self.client.get(reverse("person-detail", args=[run_id, guest["id"]])).json()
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
            detail = self.client.get(reverse("person-detail", args=[run_id, person["id"]])).json()
            road_claims = [item for item in detail["known_evidence"] if item["subject_id"] == "road"]
            self.assertEqual(len(road_claims), 1, person["id"])
            expected_source = ("weather_service_update" if person["id"] == manager["id"]
                               else "manager_internal_briefing")
            self.assertEqual(road_claims[0]["source"], expected_source, person["id"])

        report = next(event for event in run["events"] if event["kind"] == "road_closure_report_received")
        briefing = next(event for event in run["events"] if event["kind"] == "manager_shared_road_closure_internally")
        self.assertEqual(report["time"], manager_report["learned_at"])
        self.assertEqual(briefing["causal_event_sequence"], report["sequence"])
