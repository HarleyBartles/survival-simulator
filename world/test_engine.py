from collections import Counter
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import simpy
from django.test import SimpleTestCase

from world.codex import (ActivityEventName, ActivityFailureReason, ActivityInterruptionReasonName,
                         ActivityWaitReasonName, MealPreparationStatusName,
                         MealRequestStatusName,
                         MealServiceEventName, MealWindowName, PressureDeferralEventName, RoomVisitEventName,
                         StaffScheduleEventName, StaffScheduleName, StaffTaskOfferExpiryOutcomeName,
                         StaffWorkEventName, StaffWorkName, STAFF_SCHEDULE_DEFINITIONS,
                         NoticeEventName, PersonHistoryEventName,
                         HousekeepingDemandEventName,
                         MEAL_SERVICE_WINDOWS, ScenarioEventName, PressureName,
                         PRESSURE_DEFINITIONS, meal_seat_wait_seconds)
from world.engine import (EngineRuntime, NEED_RATES_PER_HOUR, PHYSICAL_EXPOSURE_RECIPIENTS_KEY,
                          _stable_same_time_event_order, advance_to_next_boundary)
from world.history.views import reduce_person_state_events
from world.run_runtime import RunRuntime


def shared_resource_snapshot():
    return {
        "simulation_time": 0,
        "people": [
            {"id": "p1", "location_id": "lounge", "traits": {"patience": 0.5},
             "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}},
            {"id": "p2", "location_id": "lounge", "traits": {"patience": 0.5},
             "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}},
        ],
        "locations": [
            {"id": "lounge", "activities": ["eat"], "capacities": {"eat": 1}},
        ],
        "connections": [],
        "activities": [
            {"id": 1, "person_id": "p1", "activity_code": "eat", "target_location_id": "lounge",
             "route": [], "route_index": 0, "stage": "service", "status": "running",
             "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 1,
             "service_window_code": "dinner", "wait_reason": ""},
            {"id": 2, "person_id": "p2", "activity_code": "eat", "target_location_id": "lounge",
             "route": [], "route_index": 0, "stage": "service", "status": "waiting_resource",
             "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 2,
             "service_window_code": "dinner", "wait_reason": ""},
        ],
        "meal_requests": [
            {"activity_id": 1, "status": "ready", "service_window": "dinner",
             "service_location_code": "lounge"},
        ],
    }


def staff_schedule_snapshot(now, schedule_codes, staff_tasks=None):
    return {
        "simulation_time": now,
        "people": [{"id": person_id, "role": "staff",
                    "job_code": STAFF_SCHEDULE_DEFINITIONS[schedule_code].job_code.value,
                    "staff_schedule_code": schedule_code.value, "supervisor_id": None,
                    "location_id": "staff-room",
                    "needs": {"hunger": 0.95, "thirst": 0.95, "fatigue": 0.95,
                              "recreation": 0.95, "danger": 0.05}}
                   for person_id, schedule_code in schedule_codes],
        "locations": [{"id": "kitchen", "activities": [], "capacities": {}}],
        "connections": [], "activities": [], "staff_tasks": staff_tasks or [],
    }


def behavioral_boundary(result):
    """Project a boundary onto observable simulation behavior, excluding engine internals."""
    state_fields = (
        "simulation_time", "observation_end_seconds", "observation_interval_start_seconds",
        "observation_boundary_pending_at", "people", "locations", "connections", "activities",
        "meal_requests", "meal_batches", "staff_tasks", "room_offers", "housekeeping_tasks",
        "housekeeping_demand", "resource_claims", "resource_queues",
    )
    state = {key: deepcopy(result[key]) for key in state_fields if key in result}
    arrivals = []
    arrivals_by_person = {}
    arrivals_by_destination = {}
    exposure_by_arrival = {}
    exposure_entries = result.get(PHYSICAL_EXPOSURE_RECIPIENTS_KEY, [])
    for entry in exposure_entries:
        event = result["events"][entry["event_index"]]
        identity = (event["time"], event.get("person_id"), event.get("activity_id"),
                    event.get("location_id"))
        exposure_by_arrival[identity] = tuple(entry["recipient_codes"])
    event_counts = Counter()
    events_by_person = {}
    for event in result.get("events", []):
        payload = repr(sorted(event.items()))
        event_counts[payload] += 1
        if event.get("person_id") is not None:
            events_by_person.setdefault(event["person_id"], []).append(payload)
        if event.get("kind") == PersonHistoryEventName.ARRIVED.value:
            identity = (event["time"], event.get("person_id"), event.get("activity_id"),
                        event.get("location_id"))
            arrivals.append(identity)
            arrivals_by_person.setdefault(identity[1], []).append(identity)
            arrivals_by_destination.setdefault(identity[3], []).append(identity)
    return {
        "state": state,
        "event_meaning_counts": event_counts,
        "per_person_event_sequence": events_by_person,
        "arrivals": Counter(arrivals),
        "arrivals_by_person": arrivals_by_person,
        "arrivals_by_destination": arrivals_by_destination,
        "exposure_by_arrival": exposure_by_arrival,
    }


class RunRuntimeOwnerBindingTests(SimpleTestCase):
    def test_boundary_advance_requires_runtime_owner_pair_to_match(self):
        owner_id = "worker-a"
        generation = 4
        snapshot = shared_resource_snapshot()

        owned = RunRuntime(
            run_id=1, revision=8, snapshot=deepcopy(snapshot),
            owner_id=owner_id, fencing_generation=generation,
        )
        owned_result = owned.advance_one_boundary(
            run_id=1, revision=8, owner_id=owner_id, fencing_generation=generation,
        )
        self.assertTrue(owned_result["events"])
        self.assertIsNotNone(owned.engine.state)

        unowned = RunRuntime(run_id=2, revision=3, snapshot=deepcopy(snapshot))
        unowned_state_before = deepcopy(unowned.state)
        with self.assertRaisesRegex(RuntimeError, "stale owner generation"):
            unowned.advance_one_boundary(
                run_id=2, revision=3, owner_id=owner_id, fencing_generation=generation,
            )
        self.assertEqual(unowned.state, unowned_state_before)

        direct = RunRuntime(run_id=3, revision=5, snapshot=deepcopy(snapshot))
        direct_result = direct.advance_one_boundary(run_id=3, revision=5)
        self.assertTrue(direct_result["events"])
        self.assertIsNotNone(direct.engine.state)


class ReconstructedSimPyTests(SimpleTestCase):
    def test_retained_restaurant_allocator_records_later_table_claim(self):
        initial = {
            "simulation_time": 0,
            "people": [{"id": f"guest-{index}", "role": "guest",
                        "location_id": "restaurant", "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                                  "recreation": 0.0, "danger": 0.0}}
                       for index in range(1, 5)],
            "locations": [{"id": "restaurant", "activities": ["eat"],
                            "capacities": {"eat": 4}}],
            "connections": [],
            "restaurant_tables": [{"code": "table-one", "seat_capacity": 2},
                                   {"code": "table-two", "seat_capacity": 2}],
            "restaurant_table_claims": [
                {"table_code": "table-one", "cohort_code": "solo-1"},
                {"table_code": "table-two", "cohort_code": "solo-2"},
            ],
            "activities": [
                {"id": index, "person_id": f"guest-{index}", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": duration,
                 "duration_seconds": duration, "created_sequence": index,
                 "started_at": 0, "service_window_code": "dinner"}
                for index, duration in ((1, 10), (2, 20))
            ] + [
                {"id": index, "person_id": f"guest-{index}", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "wait_reason": "seating",
                 "remaining_seconds": 600, "duration_seconds": 600,
                 "created_sequence": index, "started_at": 0,
                 "service_window_code": "dinner", "resource_requested_at": 0}
                for index in (3, 4)
            ],
            "meal_requests": [
                {"activity_id": str(index), "person_id": f"guest-{index}",
                 "status": "ready", "service_window": "dinner",
                 "service_location_code": "restaurant", "table_code": f"table-{name}",
                 "table_claim_code": f"solo-{index}"}
                for index, name in ((1, "one"), (2, "two"))
            ],
        }
        runtime = EngineRuntime(initial)
        rebuild_state = initial

        warm_first = runtime.advance_one_boundary()
        rebuild_first = advance_to_next_boundary(rebuild_state)
        warm_second = runtime.advance_one_boundary()
        rebuild_second = advance_to_next_boundary(rebuild_first)

        self.assertEqual(warm_first["simulation_time"], 10)
        self.assertEqual(warm_second["simulation_time"], 20)
        allocation = next(
            event for event in warm_second["events"]
            if event["kind"] == MealServiceEventName.TABLE_ALLOCATION_COMMITTED.value
        )
        rebuilt_allocation = next(
            event for event in rebuild_second["events"]
            if event["kind"] == MealServiceEventName.TABLE_ALLOCATION_COMMITTED.value
        )
        self.assertEqual(allocation["member_table_codes"], {"guest-4": "table-two"})
        self.assertEqual(allocation["member_table_codes"], rebuilt_allocation["member_table_codes"])
        runtime.discard()

    def test_housekeeping_due_at_observation_end_is_emitted_when_resumed_at_0600(self):
        opening = 6 * 3_600
        state = {
            "simulation_time": opening - 1,
            "observation_end_seconds": opening,
            "observation_interval_start_seconds": opening - 1,
            "people": [], "locations": [], "connections": [], "activities": [],
        }

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], opening)
        self.assertEqual([event["kind"] for event in paused["events"]], ["observation_window_ended"])

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = opening
        resumed = advance_to_next_boundary(paused)

        demand = [event for event in resumed["events"]
                  if event["kind"] == HousekeepingDemandEventName.GENERATION_DUE.value]
        self.assertEqual(len(demand), 1)
        self.assertEqual(demand[0]["time"], opening)

    def test_run_runtime_reuses_environment_with_rebuild_path_semantic_parity(self):
        initial = shared_resource_snapshot()
        runtime = EngineRuntime(initial)
        baseline = initial

        warm_first = deepcopy(runtime.advance_one_boundary())
        first_environment = runtime.environment
        baseline_first = advance_to_next_boundary(baseline)
        warm_second = deepcopy(runtime.advance_one_boundary())
        baseline_second = advance_to_next_boundary(baseline_first)

        self.assertIs(runtime.environment, first_environment)
        self.assertEqual(behavioral_boundary(warm_first), behavioral_boundary(baseline_first))
        self.assertEqual(behavioral_boundary(warm_second), behavioral_boundary(baseline_second))

        runtime.discard()

    def test_retained_process_deadlines_survive_multiple_semantic_boundaries(self):
        initial = shared_resource_snapshot()
        room = {"id": "quiet-room", "activities": ["read"], "capacities": {}}
        initial["locations"].append(room)
        for person_id in ("p3", "p4", "p5"):
            initial["people"].append({
                "id": person_id, "location_id": "quiet-room", "traits": {"patience": 0.5},
                "needs": {"hunger": 0.0, "thirst": 0.0, "fatigue": 0.0,
                          "recreation": 0.0, "danger": 0.0},
            })
        for activity_id, person_id, duration in ((3, "p3", 100), (4, "p4", 20),
                                                  (5, "p5", 50)):
            initial["activities"].append({
                "id": activity_id, "person_id": person_id, "activity_code": "read",
                "target_location_id": "quiet-room", "route": [], "route_index": 0,
                "stage": "service", "status": "running", "remaining_seconds": duration,
                "duration_seconds": duration, "created_sequence": activity_id,
                "wait_reason": "",
            })

        runtime = EngineRuntime(initial)
        rebuild_state = initial
        observed_times = []
        for _ in range(8):
            warm_state = runtime.advance_one_boundary()
            rebuild_state = advance_to_next_boundary(rebuild_state)
            self.assertEqual(behavioral_boundary(warm_state), behavioral_boundary(rebuild_state))
            observed_times.append(warm_state["simulation_time"])
            if warm_state["simulation_time"] >= 50:
                break

        self.assertIn(20, observed_times)
        self.assertIn(50, observed_times)
        activity_at_50 = next(item for item in warm_state["activities"] if item["id"] == 3)
        self.assertEqual(activity_at_50["remaining_seconds"], 50)
        self.assertNotIn("_stage_due_at", activity_at_50)
        runtime.discard()

    def test_retained_and_rebuilt_same_destination_arrivals_preserve_exposure_behavior(self):
        initial = {
            "simulation_time": 0,
            "people": [
                {"id": "first", "location_id": "lobby", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "second", "location_id": "lobby", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "lobby", "activities": [], "capacities": {}},
                {"id": "hall", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 2}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "first", "activity_code": "watch_tv",
                 "target_location_id": "lounge",
                 "route": [{"from": "lobby", "to": "hall", "seconds": 10},
                           {"from": "hall", "to": "lounge", "seconds": 10}],
                 "route_index": 0, "stage": "travel", "status": "running",
                 "remaining_seconds": 10, "duration_seconds": 600, "created_sequence": 1},
                {"id": 2, "person_id": "second", "activity_code": "watch_tv",
                 "target_location_id": "lounge",
                 "route": [{"from": "lobby", "to": "lounge", "seconds": 20}],
                 "route_index": 0, "stage": "travel", "status": "running",
                 "remaining_seconds": 20, "duration_seconds": 600, "created_sequence": 2},
            ],
        }
        runtime = EngineRuntime(initial)
        rebuild_state = advance_to_next_boundary(initial)
        warm_first = runtime.advance_one_boundary()
        self.assertEqual(warm_first, rebuild_state)

        warm_second = runtime.advance_one_boundary()
        rebuild_second = advance_to_next_boundary(rebuild_state)
        self.assertEqual(warm_second["simulation_time"], 20)

        warm_behavior = behavioral_boundary(warm_second)
        rebuild_behavior = behavioral_boundary(rebuild_second)
        self.assertEqual(warm_behavior, rebuild_behavior)
        self.assertEqual([key[1] for key in warm_behavior["arrivals_by_destination"]["lounge"]],
                         ["first", "second"])
        self.assertEqual(warm_behavior["exposure_by_arrival"][(20, "first", 1, "lounge")], ())
        self.assertEqual(warm_behavior["exposure_by_arrival"][(20, "second", 2, "lounge")],
                         ("first",))
        runtime.discard()

    def test_retained_and_rebuilt_processes_match_behavior_across_distinct_destinations(self):
        people = [
            {"id": person_id, "location_id": origin, "needs": {
                "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}}
            for person_id, origin in (("first", "lobby"), ("second", "entrance"),
                                      ("third", "staff-room"), ("fourth", "lounge-d"))
        ]
        locations = [
            {"id": code, "activities": ["watch_tv"], "capacities": {"watch_tv": 3}}
            for code in ("lobby", "entrance", "staff-room", "hall", "lounge-a",
                         "lounge-b", "lounge-c", "lounge-d")
        ]
        activities = [
            {"id": 1, "person_id": "first", "activity_code": "watch_tv",
             "target_location_id": "lounge-a",
             "route": [{"from": "lobby", "to": "hall", "seconds": 10},
                       {"from": "hall", "to": "lounge-a", "seconds": 10}],
             "route_index": 0, "stage": "travel", "status": "running",
             "remaining_seconds": 10, "duration_seconds": 600, "created_sequence": 1},
            {"id": 2, "person_id": "second", "activity_code": "watch_tv",
             "target_location_id": "lounge-b",
             "route": [{"from": "entrance", "to": "lounge-b", "seconds": 20}],
             "route_index": 0, "stage": "travel", "status": "running",
             "remaining_seconds": 20, "duration_seconds": 600, "created_sequence": 2},
            {"id": 3, "person_id": "third", "activity_code": "watch_tv",
             "target_location_id": "lounge-c",
             "route": [{"from": "staff-room", "to": "lounge-c", "seconds": 20}],
             "route_index": 0, "stage": "travel", "status": "running",
             "remaining_seconds": 20, "duration_seconds": 600, "created_sequence": 3},
            {"id": 4, "person_id": "fourth", "activity_code": "watch_tv",
             "target_location_id": "lounge-d", "route": [], "route_index": 0,
             "stage": "service", "status": "running", "remaining_seconds": 20,
             "duration_seconds": 20, "created_sequence": 4, "wait_reason": ""},
        ]
        initial = {"simulation_time": 0, "people": people, "locations": locations,
                   "connections": [], "activities": activities}
        runtime = EngineRuntime(initial)
        rebuild_state = advance_to_next_boundary(initial)
        warm_first = runtime.advance_one_boundary()
        self.assertEqual(warm_first, rebuild_state)

        warm_second = runtime.advance_one_boundary()
        rebuild_second = advance_to_next_boundary(rebuild_state)

        self.assertEqual(warm_second["simulation_time"], 20)

        self.assertEqual(behavioral_boundary(warm_second), behavioral_boundary(rebuild_second))
        runtime.discard()

    def test_late_reception_service_arrival_emits_typed_deadline_cancellation(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "staff-reception", "role": "staff", "location_id": "lobby",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.2,
                                  "recreation": 0.2, "danger": 0.0}}],
            "locations": [{"id": "lobby", "activities": [], "capacities": {}},
                          {"id": "reception", "activities": [], "capacities": {}}],
            "connections": [{"origin": "lobby", "destination": "reception",
                             "travel_seconds": 20}],
            "activities": [{"id": 19, "person_id": "staff-reception", "kind": "staff_work",
                            "activity_code": "reception_service", "staff_task_id": "reception:1",
                            "target_location_id": "reception",
                            "route": [{"from": "lobby", "to": "reception", "seconds": 20}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 20, "duration_seconds": 20,
                            "created_sequence": 1, "wait_reason": ""}],
            "staff_tasks": [{"id": "reception:1", "template_code": "reception_service",
                             "status": "claimed", "target_location_id": "reception",
                             "available_at": 100, "expires_at": 1_000,
                             "owner_person_id": "staff-reception",
                             "reception_request_id": "request-1",
                             "reception_request_deadline_at": 110}],
        }

        result = advance_to_next_boundary(state)

        cancellations = [event for event in result["events"]
                         if event["kind"] == ActivityEventName.CANCELLED.value]
        self.assertEqual(result["simulation_time"], 120)
        self.assertEqual(result["activities"][0]["status"], "cancelled")
        self.assertEqual(len(cancellations), 1)
        self.assertEqual(cancellations[0]["person_id"], "staff-reception")
        self.assertEqual(cancellations[0]["activity_id"], 19)
        self.assertEqual(cancellations[0]["request_id"], "request-1")
        self.assertEqual(cancellations[0]["deadline_at"], 110)
        self.assertEqual(cancellations[0]["reason_code"], "reception_service_deadline")

    def test_restaurant_board_attempt_event_precedes_wait_on_public_edge_both_directions(self):
        for origin, destination in (("corridor-f0", "restaurant"),
                                    ("restaurant", "corridor-f0")):
            with self.subTest(origin=origin, destination=destination):
                state = {
                    "simulation_time": 100,
                    "people": [{"id": "guest-1", "role": "guest", "location_id": origin,
                                "traits": {"patience": 0.5},
                                "needs": {"hunger": 0.5, "thirst": 0.2, "fatigue": 0.2,
                                          "recreation": 0.2, "danger": 0.0}}],
                    "locations": [{"id": code, "activities": [], "capacities": {}}
                                  for code in ("corridor-f0", "restaurant")],
                    "connections": [],
                    "activities": [{
                        "id": 81, "person_id": "guest-1", "activity_code": "read",
                        "target_location_id": destination,
                        "route": [{"from": origin, "to": destination, "seconds": 12}],
                        "route_index": 0, "stage": "travel", "status": "running",
                        "remaining_seconds": 12, "duration_seconds": 12,
                        "created_sequence": 1,
                    }],
                }
                result = advance_to_next_boundary(state)
                attempt, = [event for event in result["events"]
                            if event["kind"] == NoticeEventName.PASSAGE_ATTEMPTED.value]
                self.assertEqual(attempt["time"], 100)
                self.assertEqual(attempt["from_location_code"], origin)
                self.assertEqual(attempt["to_location_code"], destination)
                self.assertEqual(result["simulation_time"], 112)
                departure, = [event for event in result["events"]
                              if event["kind"] == "person_departed"]
                arrival, = [event for event in result["events"]
                            if event["kind"] == "person_arrived"]
                self.assertEqual((departure["time"], departure["from_location_code"],
                                  departure["to_location_code"]), (100, origin, destination))
                self.assertEqual((arrival["time"], arrival["location_id"]), (112, destination))
                self.assertLess(result["events"].index(attempt), next(
                    index for index, event in enumerate(result["events"])
                    if event.get("kind") == "person_arrived"))

    def test_engine_records_reachable_wait_activity_transition(self):
        result = advance_to_next_boundary(shared_resource_snapshot())

        transitions = [event for event in result["events"]
                       if event["kind"] == ActivityEventName.STATE_CHANGED.value]
        self.assertTrue(any(event["activity_id"] == 2
                            and event["to_status"] == "waiting_resource"
                            and event["to_wait_reason"] == "seating"
                            for event in transitions))

    def test_kitchen_edge_does_not_trigger_the_public_restaurant_board(self):
        state = {
            "simulation_time": 200,
            "people": [{"id": "cook-1", "role": "staff", "location_id": "corridor-f0",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.5, "thirst": 0.2, "fatigue": 0.2,
                                  "recreation": 0.2, "danger": 0.0}}],
            "locations": [{"id": code, "activities": [], "capacities": {}}
                          for code in ("corridor-f0", "kitchen")],
            "connections": [],
            "activities": [{
                "id": 82, "person_id": "cook-1", "activity_code": "read",
                "target_location_id": "kitchen",
                "route": [{"from": "corridor-f0", "to": "kitchen", "seconds": 12}],
                "route_index": 0, "stage": "travel", "status": "running",
                "remaining_seconds": 12, "duration_seconds": 12, "created_sequence": 1,
            }],
        }
        result = advance_to_next_boundary(state)
        self.assertFalse(any(event["kind"] == NoticeEventName.PASSAGE_ATTEMPTED.value
                             for event in result["events"]))

    def test_pending_staff_room_offer_expires_at_its_persisted_deadline_without_owner_identity(self):
        state = {
            "simulation_time": 100,
            "people": [], "locations": [], "connections": [], "activities": [],
            "staff_room_offers": [{
                "id": "room-offer:private-owner:17", "status": "pending", "expires_at": 160,
                "causal_event_sequence": 12,
            }],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 160)
        self.assertEqual(result["events"], [{
            "kind": "staff_room_offer_expired", "time": 160,
            "causal_event_sequence": 12, "actor_ids": [],
        }])

    def test_room_offer_expiry_at_exclusive_cap_waits_for_explicit_continuation(self):
        end = 160
        state = {
            "simulation_time": 100, "observation_end_seconds": end,
            "observation_interval_start_seconds": 100,
            "people": [], "locations": [], "connections": [], "activities": [],
            "staff_room_offers": [{
                "id": "room-offer:private-owner:18", "status": "pending", "expires_at": end,
                "causal_event_sequence": 13,
            }],
        }

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], end)
        self.assertTrue(paused["observation_window_ended"])
        self.assertEqual([item["kind"] for item in paused["events"]], ["observation_window_ended"])
        self.assertEqual(paused["staff_room_offers"][0]["status"], "pending")

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = end
        continued = advance_to_next_boundary(paused)

        expiry_events = [item for item in continued["events"]
                         if item["kind"] == "staff_room_offer_expired"]
        self.assertEqual(len(expiry_events), 1)
        self.assertEqual(expiry_events[0]["time"], end)
        self.assertEqual(expiry_events[0]["causal_event_sequence"], 13)

    def test_exclusive_observation_end_defers_exact_scenario_event_until_continuation(self):
        end = 3_600
        state = {
            "simulation_time": 0,
            "observation_end_seconds": end,
            "observation_interval_start_seconds": 0,
            "people": [], "locations": [], "connections": [], "activities": [],
            "scenario_events": [{"time": end,
                                 "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
                                 "payload": {"reason": "test"}}],
        }

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], end)
        self.assertEqual([event["kind"] for event in paused["events"]], ["observation_window_ended"])
        self.assertEqual(paused["events"][0]["interval_start_seconds"], 0)
        self.assertTrue(paused["observation_window_ended"])

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = end
        continued = advance_to_next_boundary(paused)

        matching = [event for event in continued["events"]
                    if event["kind"] == ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value]
        self.assertEqual(len(matching), 1)
        self.assertEqual(matching[0]["time"], end)

    def test_exclusive_observation_end_preserves_work_due_at_the_end_for_continuation(self):
        end = 600
        state = {
            "simulation_time": 0,
            "observation_end_seconds": end,
            "observation_interval_start_seconds": 0,
            "people": [{"id": "guest-1", "role": "guest", "location_id": "room",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.9,
                                  "recreation": 0.2, "danger": 0.0}}],
            "locations": [{"id": "room", "activities": ["rest"], "capacities": {}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "guest-1", "activity_code": "rest",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": end,
                            "duration_seconds": end, "created_sequence": 1, "started_at": 0}],
        }

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], end)
        self.assertEqual([event["kind"] for event in paused["events"]], ["observation_window_ended"])
        self.assertEqual(paused["activities"][0]["status"], "running")
        self.assertEqual(paused["activities"][0]["remaining_seconds"], 0)

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = end
        continued = advance_to_next_boundary(paused)

        completions = [event for event in continued["events"]
                       if event["kind"] == ActivityEventName.COMPLETED.value]
        self.assertEqual(len(completions), 1)
        self.assertEqual(completions[0]["time"], end)
        self.assertEqual(continued["activities"][0]["status"], "complete")

    def test_exclusive_observation_end_defers_staff_transition_until_continuation(self):
        end = 23 * 3_600
        state = staff_schedule_snapshot(end - 1, [("cook-a", StaffScheduleName.OVERNIGHT_COOK_EARLY)])
        state.update({
            "observation_end_seconds": end,
            "observation_interval_start_seconds": end - 1,
            "staff_breaks": {StaffScheduleName.OVERNIGHT_COOK_EARLY.value: {
                "start_seconds": end, "end_seconds": end + 3_600,
            }},
        })

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], end)
        self.assertEqual([event["kind"] for event in paused["events"]], ["observation_window_ended"])

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = end
        continued = advance_to_next_boundary(paused)

        transitions = [event for event in continued["events"]
                       if event["kind"] == StaffScheduleEventName.BREAK_OPENED.value]
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]["time"], end)

    def test_exclusive_observation_end_defers_threshold_until_continuation_once(self):
        end = 3_600
        pressure = PressureName.HUNGER.value
        threshold = PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
        start_value = threshold - NEED_RATES_PER_HOUR[pressure]
        state = {
            "simulation_time": 0,
            "observation_end_seconds": end,
            "observation_interval_start_seconds": 0,
            "people": [{"id": "guest-1", "role": "guest", "location_id": "room",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": start_value, "thirst": 0.1, "fatigue": 0.2,
                                  "recreation": 0.2, "danger": 0.0}}],
            "locations": [{"id": "room", "activities": [], "capacities": {}}],
            "connections": [], "activities": [],
        }

        paused = advance_to_next_boundary(state)

        self.assertEqual(paused["simulation_time"], end)
        self.assertEqual(paused["events"][0]["deferred_thresholds"],
                         [{"person_id": "guest-1", "pressure": pressure}])

        paused["observation_end_seconds"] = None
        paused["observation_boundary_pending_at"] = end
        paused["observation_deferred_thresholds"] = paused["events"][0]["deferred_thresholds"]
        continued = advance_to_next_boundary(paused)
        reached = [event for event in continued["events"]
                   if event["kind"] == "pressure_threshold_reached"]
        self.assertEqual(len(reached), 1)
        self.assertEqual((reached[0]["time"], reached[0]["pressure"]), (end, pressure))

        continued["observation_boundary_pending_at"] = None
        following = advance_to_next_boundary(continued)
        self.assertFalse(any(event["kind"] == "pressure_threshold_reached"
                             and event["pressure"] == pressure
                             for event in following.get("events", [])))

    def test_frozen_three_person_party_commits_two_table_claim_before_any_orders(self):
        now = 18 * 3_600 + 300
        state = {
            "simulation_time": now,
            "people": [{"id": f"guest-{index}", "role": "guest", "location_id": "restaurant",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}
                       for index in (1, 2, 3)],
            "locations": [{"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 4}}],
            "connections": [],
            "restaurant_tables": [{"code": "two-a", "seat_capacity": 2},
                                  {"code": "two-b", "seat_capacity": 2}],
            "restaurant_table_claims": [],
            "party_meal_cohorts": [{"plan_code": "plan-a", "service_window": "dinner",
                                    "opening_at": now - 300, "cutoff_at": now,
                                    "member_ids": ["guest-1", "guest-2", "guest-3"]}],
            "activities": [{"id": index, "person_id": f"guest-{index}", "activity_code": "eat",
                            "target_location_id": "restaurant", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 600,
                            "duration_seconds": 600, "created_sequence": index, "started_at": now,
                            "service_window_code": "dinner", "resource_requested_at": now}
                           for index in (1, 2, 3)],
            "meal_requests": [],
        }

        result = advance_to_next_boundary(state)

        allocation = next(event for event in result["events"]
                          if event["kind"] == MealServiceEventName.TABLE_ALLOCATION_COMMITTED.value)
        orders = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.ORDER_PLACED.value]
        self.assertEqual(allocation["table_codes"], ["two-a", "two-b"])
        self.assertEqual(allocation["member_table_codes"], {
            "guest-1": "two-a", "guest-2": "two-a", "guest-3": "two-b",
        })
        self.assertEqual(len(orders), 3)
        self.assertEqual({item["cohort_code"] for item in orders}, {"party-plan-plan-a"})
        self.assertEqual({item["table_code"] for item in orders}, {"two-a", "two-b"})
        self.assertLess(result["events"].index(allocation), min(result["events"].index(item) for item in orders))

    def test_joined_party_releases_both_tables_only_after_every_member_finishes(self):
        now = 18 * 3_600
        people = [f"guest-{index}" for index in (1, 2, 3, 4)]
        state = {
            "simulation_time": now,
            "people": [{"id": person, "role": "guest", "location_id": "restaurant",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}} for person in people],
            "locations": [{"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 4}}],
            "connections": [],
            "restaurant_tables": [{"code": "two-a", "seat_capacity": 2},
                                  {"code": "two-b", "seat_capacity": 2}],
            "restaurant_table_claims": [
                {"table_code": "two-a", "cohort_code": "party-plan-plan-a"},
                {"table_code": "two-b", "cohort_code": "party-plan-plan-a"},
            ],
            "activities": [{"id": index, "person_id": person, "activity_code": "eat",
                            "target_location_id": "restaurant", "route": [], "route_index": 0,
                            "stage": "service", "status": "running" if index < 4 else "waiting_resource",
                            "remaining_seconds": index if index < 4 else 600,
                            "duration_seconds": 600, "created_sequence": index, "started_at": now,
                            "service_window_code": "dinner",
                            "wait_reason": "" if index < 4 else "seating",
                            "resource_requested_at": now if index == 4 else None}
                           for index, person in enumerate(people, 1)],
            "meal_requests": [{"activity_id": str(index), "person_id": people[index - 1],
                               "status": "ready", "activity_status": "running",
                               "service_window": "dinner", "service_location_code": "restaurant",
                               "table_code": "two-a" if index <= 2 else "two-b",
                               "table_claim_code": "party-plan-plan-a"}
                              for index in (1, 2, 3)],
        }

        first = advance_to_next_boundary(state)
        self.assertFalse(any(event["kind"] == MealServiceEventName.TABLE_ALLOCATION_RELEASED.value
                             for event in first["events"]))
        second = advance_to_next_boundary(first)
        self.assertFalse(any(event["kind"] == MealServiceEventName.TABLE_ALLOCATION_RELEASED.value
                             for event in second["events"]))
        result = advance_to_next_boundary(second)

        releases = [event for event in result["events"]
                    if event["kind"] == MealServiceEventName.TABLE_ALLOCATION_RELEASED.value]
        self.assertEqual(len(releases), 1)
        self.assertEqual(releases[0]["table_codes"], ["two-a", "two-b"])
        self.assertEqual(releases[0]["actor_ids"], people[:3])
        self.assertEqual(len([event for event in result["events"]
                              if event["kind"] == ActivityEventName.COMPLETED.value]), 1)
        waiter_order = next(event for event in result["events"]
                            if event["kind"] == MealServiceEventName.ORDER_PLACED.value)
        self.assertEqual(waiter_order["person_id"], "guest-4")

    def test_restaurant_claims_smallest_fitting_free_table_then_next_table(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [
                {"id": f"guest-{index}", "role": "guest", "location_id": "restaurant",
                 "traits": {"patience": 0.5},
                 "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                           "recreation": 0.0, "danger": 0.0}}
                for index in (1, 2)
            ],
            "locations": [{"id": "restaurant", "activities": ["eat"],
                           "capacities": {"eat": 6}}],
            "connections": [],
            "restaurant_tables": [
                {"code": "table-four", "seat_capacity": 4},
                {"code": "table-two", "seat_capacity": 2},
            ],
            "restaurant_table_claims": [],
            "activities": [
                {"id": index, "person_id": f"guest-{index}", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 300,
                 "duration_seconds": 300, "created_sequence": index,
                 "started_at": now, "service_window_code": "dinner", "wait_reason": ""}
                for index in (1, 2)
            ],
            "meal_requests": [],
        }

        result = advance_to_next_boundary(state)

        placed = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.ORDER_PLACED.value]
        self.assertEqual([(item["person_id"], item["table_code"]) for item in placed],
                         [("guest-1", "table-two"), ("guest-2", "table-four")])
        self.assertEqual([item["table_claim_code"] for item in result["meal_requests"]],
                         ["solo-1", "solo-2"])

    def test_restaurant_table_claims_hold_inventory_after_engine_reconstruction(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [
                {"id": f"guest-{index}", "role": "guest", "location_id": "restaurant",
                 "traits": {"patience": 0.5},
                 "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                           "recreation": 0.0, "danger": 0.0}}
                for index in (1, 2)
            ],
            "locations": [{"id": "restaurant", "activities": ["eat"],
                           "capacities": {"eat": 6}}],
            "connections": [],
            "restaurant_tables": [
                {"code": "table-two", "seat_capacity": 2},
                {"code": "table-four", "seat_capacity": 4},
            ],
            "restaurant_table_claims": [{"table_code": "table-two", "cohort_code": "solo-1"}],
            "activities": [
                {"id": 1, "person_id": "guest-1", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "wait_reason": "meal_preparation",
                 "remaining_seconds": 300, "duration_seconds": 300, "created_sequence": 1,
                 "started_at": now, "service_window_code": "dinner"},
                {"id": 2, "person_id": "guest-2", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 300,
                 "duration_seconds": 300, "created_sequence": 2,
                 "started_at": now, "service_window_code": "dinner", "wait_reason": ""},
            ],
            "meal_requests": [{"activity_id": "1", "status": "pending",
                               "service_window": "dinner", "service_location_code": "restaurant",
                               "table_code": "table-two", "table_claim_code": "solo-1"}],
        }

        result = advance_to_next_boundary(state)

        placed = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.ORDER_PLACED.value]
        self.assertEqual([(item["person_id"], item["table_code"]) for item in placed],
                         [("guest-2", "table-four")])

    def test_completed_diner_releases_table_to_waiting_diner_in_same_boundary(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [
                {"id": f"guest-{index}", "role": "guest", "location_id": "restaurant",
                 "traits": {"patience": 0.5},
                 "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                           "recreation": 0.0, "danger": 0.0}}
                for index in (1, 2)
            ],
            "locations": [{"id": "restaurant", "activities": ["eat"],
                           "capacities": {"eat": 2}}],
            "connections": [],
            "restaurant_tables": [{"code": "table-two", "seat_capacity": 2}],
            "restaurant_table_claims": [{"table_code": "table-two", "cohort_code": "solo-1"}],
            "activities": [
                {"id": 1, "person_id": "guest-1", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 10, "created_sequence": 1, "started_at": now,
                 "service_window_code": "dinner", "wait_reason": "meal_preparation"},
                {"id": 2, "person_id": "guest-2", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "remaining_seconds": 300,
                 "duration_seconds": 300, "created_sequence": 2, "started_at": now,
                 "service_window_code": "dinner", "resource_requested_at": now, "wait_reason": "seating"},
            ],
            "meal_requests": [{"activity_id": "1", "status": "ready", "service_window": "dinner",
                               "service_location_code": "restaurant", "table_code": "table-two",
                               "table_claim_code": "solo-1"}],
        }

        result = advance_to_next_boundary(state)

        released = next(index for index, event in enumerate(result["events"])
                        if event["kind"] == MealServiceEventName.TABLE_RELEASED.value)
        placed = next(index for index, event in enumerate(result["events"])
                      if event["kind"] == MealServiceEventName.ORDER_PLACED.value)
        self.assertLess(released, placed)
        self.assertEqual(result["events"][placed]["table_code"], "table-two")
        self.assertEqual(result["events"][placed]["person_id"], "guest-2")

    def test_table_release_at_restaurant_patience_deadline_grants_seat_before_expiry(self):
        now = 18 * 3_600
        patience = 0.5
        deadline = now + 10
        requested_at = deadline - meal_seat_wait_seconds(patience)
        state = {
            "simulation_time": now,
            "people": [{"id": person, "role": "guest", "location_id": "restaurant",
                        "traits": {"patience": patience},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}
                       for person in ("holder", "waiter")],
            "locations": [{"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 2}}],
            "connections": [],
            "restaurant_tables": [{"code": "two-a", "seat_capacity": 2}],
            "restaurant_table_claims": [{"table_code": "two-a", "cohort_code": "solo-holder"}],
            "activities": [
                {"id": 1, "person_id": "holder", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 1, "started_at": now,
                 "service_window_code": "dinner", "wait_reason": "meal_preparation"},
                {"id": 2, "person_id": "waiter", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "remaining_seconds": 600,
                 "duration_seconds": 600, "created_sequence": 2, "started_at": now,
                 "service_window_code": "dinner", "wait_reason": "seating",
                 "resource_requested_at": requested_at},
            ],
            "meal_requests": [{"activity_id": "1", "person_id": "holder", "status": "ready",
                               "service_window": "dinner", "service_location_code": "restaurant",
                               "table_code": "two-a", "table_claim_code": "solo-holder"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], deadline)
        self.assertTrue(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                            and event["person_id"] == "waiter" for event in result["events"]))
        self.assertFalse(any(event["kind"] == MealServiceEventName.SEAT_WAIT_EXPIRED.value
                             and event["person_id"] == "waiter" for event in result["events"]))

    def test_paused_and_preparing_orders_advance_without_comparing_null_due_times(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [],
            "locations": [],
            "connections": [],
            "activities": [],
            "staff_tasks": [],
            "meal_requests": [{
                "activity_id": "eat-running", "status": MealRequestStatusName.PREPARING.value,
                "service_window": MealWindowName.DINNER.value,
                "service_location_code": "restaurant",
            }],
            "meal_preparations": [
                {"id": "paused-prep", "task_id": "paused-task", "activity_id": "eat-paused",
                 "person_id": "diner-paused", "location_id": "restaurant",
                 "cook_person_id": "cook-paused", "slot_number": 1,
                 "sequence": 1, "status": MealPreparationStatusName.PAUSED.value,
                 "due_at": None, "remaining_seconds": 300},
                {"id": "running-prep", "task_id": "running-task", "activity_id": "eat-running",
                 "person_id": "diner-running", "location_id": "restaurant",
                 "cook_person_id": "cook-running", "slot_number": 1,
                 "sequence": 2, "status": MealPreparationStatusName.PREPARING.value,
                 "due_at": now + 600, "remaining_seconds": 600},
            ],
        }

        result = advance_to_next_boundary(state)

        preparations = {item["id"]: item for item in result["meal_preparations"]}
        self.assertEqual(result["simulation_time"], now + 600)
        self.assertEqual(preparations["paused-prep"]["status"], MealPreparationStatusName.PAUSED.value)
        self.assertIsNone(preparations["paused-prep"]["due_at"])
        self.assertEqual(preparations["paused-prep"]["remaining_seconds"], 300)
        self.assertEqual(preparations["running-prep"]["status"], MealPreparationStatusName.FAILED.value,
                         (result["simulation_time"], result["events"], preparations["running-prep"]))
        self.assertEqual(result["meal_requests"][0]["status"], MealRequestStatusName.PENDING.value)
        burnt = [event for event in result["events"]
                 if event["kind"] == MealServiceEventName.PREPARATION_BURNT.value]
        self.assertEqual(len(burnt), 1)
        self.assertEqual(burnt[0]["activity_id"], "eat-running")

    def test_each_meal_order_finishes_on_its_own_prep_timer(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "cook", "role": "staff", "job_code": "cook",
                 "staff_schedule_code": "day_cook_early", "location_id": "kitchen",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
                *[{"id": f"diner-{index}", "role": "guest", "location_id": "restaurant",
                   "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}}
                  for index in (1, 2)],
            ],
            "locations": [
                {"id": "kitchen", "activities": [], "capacities": {}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 2}},
            ],
            "connections": [],
            "activities": [
                {"id": "cook-activity", "person_id": "cook", "activity_code": "kitchen_preparation",
                 "target_location_id": "kitchen", "staff_task_id": "cook-task", "route": [],
                 "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 1800, "duration_seconds": 1800, "created_sequence": 1},
                *[{"id": f"eat-{index}", "person_id": f"diner-{index}", "activity_code": "eat",
                   "target_location_id": "restaurant", "route": [], "route_index": 0,
                   "stage": "service", "status": "waiting_resource", "wait_reason": "meal_preparation",
                   "remaining_seconds": 600, "duration_seconds": 600, "created_sequence": index + 1,
                   "service_window_code": "dinner", "resource_requested_at": 0}
                  for index in (1, 2)],
            ],
            "meal_requests": [
                {"activity_id": "eat-1", "status": "preparing", "service_window": "dinner",
                 "service_location_code": "restaurant"},
                {"activity_id": "eat-2", "status": "preparing", "service_window": "dinner",
                 "service_location_code": "restaurant"},
            ],
            "meal_preparations": [
                {"id": "prep-1", "task_id": "cook-task", "activity_id": "eat-1",
                 "cook_person_id": "cook", "person_id": "diner-1", "location_id": "restaurant",
                 "status": "preparing", "slot_number": 1, "remaining_seconds": 600,
                 "duration_seconds": 900},
                {"id": "prep-2", "task_id": "cook-task", "activity_id": "eat-2",
                 "cook_person_id": "cook", "person_id": "diner-2", "location_id": "restaurant",
                 "status": "preparing", "slot_number": 2, "remaining_seconds": 900,
                 "duration_seconds": 900},
            ],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                              "status": "claimed", "target_location_id": "kitchen",
                              "owner_person_id": "cook", "available_at": 0, "expires_at": 86400}],
        }

        result = advance_to_next_boundary(state)

        ready = [event for event in result["events"]
                 if event["kind"] == MealServiceEventName.ORDER_READY.value]
        self.assertEqual(result["simulation_time"], 600)
        self.assertEqual([(event["activity_id"], event["time"]) for event in ready], [("eat-1", 600)],
                         (result["simulation_time"], result["events"], result["meal_preparations"]))
        preparations = {item["id"]: item for item in result["meal_preparations"]}
        self.assertEqual(preparations["prep-1"]["status"], "complete")
        self.assertEqual(preparations["prep-2"]["remaining_seconds"], 300)
        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(activities["cook-activity"]["status"], "running")
        self.assertEqual(activities["eat-1"]["status"], "running")
        self.assertEqual(activities["eat-2"]["status"], "waiting_resource")

    def test_same_second_kitchen_arrival_precedes_prep_finish(self):
        now = 0
        state = {
            "simulation_time": now, "people": [
                {"id": "cook", "role": "staff", "job_code": "cook",
                 "staff_schedule_code": "day_cook_early", "location_id": "corridor",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                           "recreation": 0, "danger": 0}},
                {"id": "diner", "role": "guest", "location_id": "restaurant",
                 "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                           "recreation": 0, "danger": 0}},
            ],
            "locations": [
                {"id": "corridor", "activities": [], "capacities": {}},
                {"id": "kitchen", "activities": [], "capacities": {}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
            ],
            "connections": [],
            "activities": [{
                "id": "cook-arrival", "person_id": "cook", "activity_code": "kitchen_preparation",
                "target_location_id": "kitchen", "staff_task_id": "cook-task",
                "route": [{"from": "corridor", "to": "kitchen", "seconds": 600}],
                "route_index": 0, "stage": "travel", "status": "running",
                "remaining_seconds": 600, "duration_seconds": 900, "created_sequence": 1,
            }],
            "meal_requests": [{"activity_id": "eat", "status": "preparing",
                               "service_window": "dinner", "service_location_code": "restaurant"}],
            "meal_preparations": [{
                "id": "prep", "sequence": 1, "task_id": "cook-task", "activity_id": "eat",
                "cook_person_id": "cook", "person_id": "diner", "location_id": "restaurant",
                "slot_number": 1, "status": "preparing", "remaining_seconds": 600,
                "due_at": 600, "duration_seconds": 900,
            }],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                             "status": "claimed", "target_location_id": "kitchen",
                             "owner_person_id": "cook", "available_at": 0, "expires_at": 3600}],
        }

        result = advance_to_next_boundary(state)

        arrival_index = next(index for index, event in enumerate(result["events"])
                             if event["kind"] == "person_arrived"
                             and event["person_id"] == "cook")
        finish_index = next(index for index, event in enumerate(result["events"])
                            if event["kind"] == MealServiceEventName.ORDER_READY.value)
        self.assertLess(arrival_index, finish_index)
        self.assertEqual(result["people"][0]["location_id"], "kitchen")
        self.assertEqual(result["meal_preparations"][0]["status"], "complete")

    def test_accepted_cook_starts_takeover_of_unassigned_running_preparation(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "cook", "role": "staff", "job_code": "cook",
                        "staff_schedule_code": "day_cook_early", "location_id": "kitchen",
                        "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}},
                       {"id": "diner", "role": "guest", "location_id": "restaurant",
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}],
            "locations": [{"id": "kitchen", "activities": [], "capacities": {}},
                          {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}}],
            "connections": [],
            "activities": [{"id": "cook-service", "person_id": "cook",
                             "activity_code": "kitchen_preparation", "target_location_id": "kitchen",
                             "staff_task_id": "cook-task", "route": [], "route_index": 0,
                             "stage": "service", "status": "running", "remaining_seconds": 900,
                             "duration_seconds": 900, "created_sequence": 1}],
            "meal_requests": [{"activity_id": "eat", "status": "preparing",
                               "service_window": "dinner", "service_location_code": "restaurant"}],
            "meal_preparations": [{"id": "prep", "sequence": 1, "task_id": "cook-task",
                                   "activity_id": "eat", "person_id": "diner",
                                   "location_id": "restaurant", "cook_person_id": None,
                                   "slot_number": None, "status": "preparing",
                                   "remaining_seconds": 600, "due_at": 600,
                                   "duration_seconds": 900}],
            "staff_tasks": [{"id": "cook-task", "template_code": "kitchen_preparation",
                             "status": "claimed", "target_location_id": "kitchen",
                             "meal_service_location_id": "restaurant", "owner_person_id": "cook",
                             "available_at": 0, "expires_at": 3_600}],
        }

        result = advance_to_next_boundary(state)

        start = next(event for event in result["events"]
                     if event["kind"] == MealServiceEventName.PREPARATION_STARTED.value)
        self.assertEqual(start["time"], 0)
        self.assertEqual(start["person_id"], "cook")
        self.assertEqual(result["meal_preparations"][0]["due_at"], 600)
        self.assertIsNone(result["meal_preparations"][0]["cook_person_id"])

    def test_scenario_outage_deadline_is_a_persistable_simulation_boundary(self):
        outage_at = 24 * 3_600 + 6 * 3_600 + 55 * 60
        state = {
            "simulation_time": outage_at - 1, "people": [], "locations": [],
            "connections": [], "activities": [], "staff_tasks": [],
            "scenario_events": [{
                "time": outage_at, "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
                "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
                "payload": {"service_code": "restaurant_guest_meals", "effective_at": outage_at},
            }],
            "restaurant_meal_service_unavailable_at": outage_at,
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], outage_at)
        self.assertEqual(result["events"], [{
            "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            "time": outage_at, "actor_ids": [], "location_id": "restaurant",
            "causal_event_sequence": None,
            "service_code": "restaurant_guest_meals", "effective_at": outage_at,
        }])

    def test_scenario_event_at_current_time_keeps_coincident_queue_observation_and_activity_state(self):
        state = shared_resource_snapshot()
        state["scenario_events"] = [{
            "time": 0, "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
            "payload": {"service_code": "restaurant_guest_meals", "effective_at": 0},
        }]

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 0)
        queue_event = next(event for event in result["events"]
                           if event["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value)
        self.assertEqual(queue_event["person_id"], "p2")
        self.assertIn("people_ahead", queue_event)
        self.assertTrue(all("_stage_due_at" not in activity and "_stage_started_at" not in activity
                            for activity in result["activities"]))
        self.assertEqual(result["activities"][1]["remaining_seconds"], 10)

    def test_locked_entrance_blocks_at_attempt_after_a_valid_route_was_started(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "guest-1", "role": "guest", "location_id": "lobby",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}},
                       {"id": "bystander", "role": "guest", "location_id": "corridor-f0",
                        "needs": {"hunger": 0.1, "thirst": 0.1, "fatigue": 0.1,
                                  "recreation": 0.1, "danger": 0}},
                       {"id": "in-flight", "role": "staff", "location_id": "corridor-f0",
                        "needs": {"hunger": 0.1, "thirst": 0.1, "fatigue": 0.1,
                                  "recreation": 0.1, "danger": 0}}],
            "locations": [{"id": "lobby", "activities": [], "capacities": {}},
                          {"id": "corridor-f0", "activities": [], "capacities": {},
                           "map_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}},
                          {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1},
                           "map_geometry": {"x": 10, "y": 0, "width": 10, "height": 10}}],
            "connections": [
                {"origin": "lobby", "destination": "corridor-f0", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "corridor-f0", "destination": "lobby", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "corridor-f0", "destination": "restaurant", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 10, "y": 5}, "is_locked": False},
                {"origin": "restaurant", "destination": "corridor-f0", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 10, "y": 5}, "is_locked": False},
            ],
            "activities": [{"id": 7, "person_id": "guest-1", "activity_code": "eat",
                            "target_location_id": "restaurant",
                            "route": [{"from": "lobby", "to": "corridor-f0", "seconds": 5},
                                      {"from": "corridor-f0", "to": "restaurant", "seconds": 10}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 5, "duration_seconds": 10,
                            "created_sequence": 1, "started_at": 0,
                            "service_window_code": "dinner"},
                           {"id": 8, "person_id": "in-flight", "activity_code": "watch_tv",
                            "target_location_id": "lobby",
                            "route": [{"from": "corridor-f0", "to": "lobby", "seconds": 50}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 50, "duration_seconds": 50,
                            "created_sequence": 2, "started_at": 0}],
            "scenario_events": [{
                "time": 5, "kind": ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
                "event_key": "scenario:restaurant-entrance:secured:5",
                "door_id": "restaurant-entrance:corridor-f0:restaurant",
                "origin_code": "corridor-f0", "destination_code": "restaurant",
            }],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 5)
        self.assertEqual(result["people"][0]["location_id"], "corridor-f0")
        activity = result["activities"][0]
        self.assertEqual(activity["status"], "failed")
        self.assertEqual(activity["route_index"], 1)
        failure = next(event for event in result["events"]
                       if event["kind"] == ActivityEventName.FAILED.value)
        self.assertEqual(failure["reason_code"], ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
        self.assertEqual(failure["location_id"], "corridor-f0")
        self.assertEqual(failure["from_location_code"], "corridor-f0")
        self.assertEqual(failure["to_location_code"], "restaurant")
        self.assertEqual(failure["lock_source_event_key"], "scenario:restaurant-entrance:secured:5")
        failure_index = result["events"].index(failure)
        failure_candidates = [entry for entry in result[
            "_physical_exposure_recipients_by_event_index"]
            if entry["event_index"] == failure_index]
        self.assertEqual(failure_candidates, [{
            "event_index": failure_index, "recipient_codes": ["bystander"],
        }])
        self.assertEqual(result["_physical_exposure_candidate_contract_version"], 2)
        self.assertFalse(any(event["kind"] == "person_arrived"
                             and event.get("location_id") == "restaurant"
                             for event in result["events"]))
        entrance = [edge for edge in result["connections"]
                    if {edge["origin"], edge["destination"]} == {"corridor-f0", "restaurant"}]
        self.assertEqual(len(entrance), 2)
        self.assertTrue(all(edge["is_locked"] for edge in entrance))

    def test_locked_reception_connection_blocks_at_actual_route_attempt(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "staff-1", "role": "staff", "location_id": "corridor-f0",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.3,
                                  "recreation": 0.2, "danger": 0}},
                       {"id": "present", "role": "guest", "location_id": "lobby",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.3,
                                  "recreation": 0.2, "danger": 0}},
                       {"id": "in-flight", "role": "guest", "location_id": "lobby",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.3,
                                  "recreation": 0.2, "danger": 0}}],
            "locations": [{"id": "corridor-f0", "activities": [], "capacities": {},
                           "map_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}},
                          {"id": "lobby", "activities": [], "capacities": {},
                           "map_geometry": {"x": 10, "y": 0, "width": 10, "height": 10}},
                          {"id": "reception", "activities": ["eat"], "capacities": {"eat": 1},
                           "map_geometry": {"x": 20, "y": 0, "width": 10, "height": 10}}],
            "connections": [
                {"origin": "corridor-f0", "destination": "lobby", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "lobby", "destination": "corridor-f0", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "lobby", "destination": "reception", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 20, "y": 5}, "is_locked": False},
                {"origin": "reception", "destination": "lobby", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 20, "y": 5}, "is_locked": False},
            ],
            "activities": [{"id": 7, "person_id": "staff-1", "activity_code": "eat",
                            "target_location_id": "reception",
                            "route": [{"from": "corridor-f0", "to": "lobby", "seconds": 5},
                                      {"from": "lobby", "to": "reception", "seconds": 10}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 5, "duration_seconds": 15,
                            "created_sequence": 1, "started_at": 0,
                            "service_window_code": "dinner"},
                           {"id": 8, "person_id": "in-flight", "activity_code": "walk",
                            "target_location_id": "corridor-f0",
                            "route": [{"from": "lobby", "to": "corridor-f0", "seconds": 30}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 30, "duration_seconds": 30,
                            "created_sequence": 2, "started_at": 0}],
            "scenario_events": [{
                "time": 5, "kind": ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                "actor_ids": [], "location_id": "lobby", "causal_event_sequence": None,
                "payload": {"event_key": "scenario:connection-door:lobby:reception:secured:5",
                            "door_id": "connection-door:lobby:reception",
                            "origin_code": "lobby", "destination_code": "reception"},
            }],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 5)
        self.assertEqual(result["people"][0]["location_id"], "lobby")
        activity = result["activities"][0]
        self.assertEqual(activity["status"], "failed")
        self.assertEqual(activity["route_index"], 1)
        failure = next(event for event in result["events"]
                       if event["kind"] == ActivityEventName.FAILED.value)
        self.assertEqual(failure["reason_code"], ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value)
        self.assertEqual(failure["from_location_code"], "lobby")
        self.assertEqual(failure["to_location_code"], "reception")
        self.assertEqual(failure["lock_source_event_key"],
                         "scenario:connection-door:lobby:reception:secured:5")
        failure_index = result["events"].index(failure)
        failure_candidates = [entry for entry in result[
            "_physical_exposure_recipients_by_event_index"]
            if entry["event_index"] == failure_index]
        self.assertEqual(failure_candidates, [{
            "event_index": failure_index, "recipient_codes": ["present"],
        }])
        reception_pair = [edge for edge in result["connections"]
                          if {edge["origin"], edge["destination"]} == {"lobby", "reception"}]
        self.assertEqual(len(reception_pair), 2)
        self.assertTrue(all(edge["is_locked"] for edge in reception_pair))
        source_event = next(event for event in result["events"]
                            if event["kind"] == ScenarioEventName.CONNECTION_DOOR_SECURED.value)
        self.assertLess(result["events"].index(source_event), result["events"].index(failure))
        self.assertFalse(any(event["kind"] == PersonHistoryEventName.ARRIVED.value
                             and event.get("location_id") == "reception"
                             for event in result["events"]))
        self.assertFalse(any(event["kind"] == PersonHistoryEventName.DEPARTED.value
                             and event.get("from_location_code") == "lobby"
                             and event.get("to_location_code") == "reception"
                             for event in result["events"]))

    def test_generic_reception_door_reopen_before_crossing_restores_passage(self):
        door_id = "connection-door:lobby:reception"
        state = {
            "simulation_time": 0,
            "people": [{"id": "staff-1", "role": "staff", "location_id": "corridor-f0",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.2, "thirst": 0.1, "fatigue": 0.3,
                                  "recreation": 0.2, "danger": 0}}],
            "locations": [{"id": "corridor-f0", "activities": [], "capacities": {},
                           "map_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}},
                          {"id": "lobby", "activities": [], "capacities": {},
                           "map_geometry": {"x": 10, "y": 0, "width": 10, "height": 10}},
                          {"id": "reception", "activities": ["eat"], "capacities": {"eat": 1},
                           "map_geometry": {"x": 20, "y": 0, "width": 10, "height": 10}}],
            "connections": [
                {"origin": "corridor-f0", "destination": "lobby", "travel_seconds": 15,
                 "is_locked": False},
                {"origin": "lobby", "destination": "corridor-f0", "travel_seconds": 15,
                 "is_locked": False},
                {"origin": "lobby", "destination": "reception", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 20, "y": 5}, "is_locked": False},
                {"origin": "reception", "destination": "lobby", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 20, "y": 5}, "is_locked": False},
            ],
            "activities": [{"id": 9, "person_id": "staff-1", "activity_code": "eat",
                            "target_location_id": "reception",
                            "route": [{"from": "corridor-f0", "to": "lobby", "seconds": 15},
                                      {"from": "lobby", "to": "reception", "seconds": 10}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 15, "duration_seconds": 25,
                            "created_sequence": 1, "started_at": 0,
                            "service_window_code": "dinner"}],
            "scenario_events": [
                {"time": 5, "kind": ScenarioEventName.CONNECTION_DOOR_SECURED.value,
                 "actor_ids": [], "location_id": "lobby", "causal_event_sequence": None,
                 "payload": {"event_key": "scenario:connection-door:lobby:reception:secured:5",
                             "door_id": door_id, "origin_code": "lobby",
                             "destination_code": "reception"}},
                {"time": 10, "kind": ScenarioEventName.CONNECTION_DOOR_REOPENED.value,
                 "actor_ids": [], "location_id": "lobby", "causal_event_sequence": None,
                 "payload": {"event_key": "scenario:connection-door:lobby:reception:reopened:10",
                             "door_id": door_id, "origin_code": "lobby",
                             "destination_code": "reception"}},
            ],
        }

        result = state
        events = []
        for _ in range(4):
            result = advance_to_next_boundary(result)
            events.extend(result["events"])
            result["scenario_events"] = [
                event for event in result["scenario_events"]
                if event["time"] > result["simulation_time"]
            ]
            if result["people"][0]["location_id"] == "reception":
                break

        self.assertEqual(result["people"][0]["location_id"], "reception",
                         msg=f"events={events!r}; activity={result['activities'][0]!r}")
        self.assertTrue(any(event["kind"] == ScenarioEventName.CONNECTION_DOOR_SECURED.value
                            for event in events))
        self.assertTrue(any(event["kind"] == ScenarioEventName.CONNECTION_DOOR_REOPENED.value
                            for event in events))
        self.assertFalse(any(event["kind"] == ActivityEventName.FAILED.value
                             and event.get("reason_code")
                             == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value
                             for event in events))
        arrivals = [event for event in result["events"]
                    if event["kind"] == PersonHistoryEventName.ARRIVED.value
                    and event.get("location_id") == "reception"]
        self.assertEqual(len(arrivals), 1)
        pair = [edge for edge in result["connections"]
                if {edge["origin"], edge["destination"]} == {"lobby", "reception"}]
        self.assertEqual(len(pair), 2)
        self.assertTrue(all(not edge["is_locked"] for edge in pair))

    def test_reopened_entrance_allows_the_same_valid_route_to_continue(self):
        state = {
            "simulation_time": 4,
            "people": [{"id": "guest-1", "role": "guest", "location_id": "lobby",
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}],
            "locations": [{"id": "lobby", "activities": [], "capacities": {}},
                          {"id": "corridor-f0", "activities": [], "capacities": {},
                           "map_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}},
                          {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1},
                           "map_geometry": {"x": 10, "y": 0, "width": 10, "height": 10}}],
            "connections": [
                {"origin": "lobby", "destination": "corridor-f0", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "corridor-f0", "destination": "lobby", "travel_seconds": 5,
                 "is_locked": False},
                {"origin": "corridor-f0", "destination": "restaurant", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 10, "y": 5}, "is_locked": True,
                 "lock_source_sequence": 2,
                 "lock_source_event_key": "scenario:restaurant-entrance:secured:0"},
                {"origin": "restaurant", "destination": "corridor-f0", "travel_seconds": 10,
                 "door": {"axis": "vertical", "x": 10, "y": 5}, "is_locked": True,
                 "lock_source_sequence": 2,
                 "lock_source_event_key": "scenario:restaurant-entrance:secured:0"},
            ],
            "activities": [{"id": 8, "person_id": "guest-1", "activity_code": "eat",
                            "target_location_id": "restaurant",
                            "route": [{"from": "lobby", "to": "corridor-f0", "seconds": 5},
                                      {"from": "corridor-f0", "to": "restaurant", "seconds": 10}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 1, "duration_seconds": 15,
                            "created_sequence": 1, "started_at": 0,
                            "service_window_code": "dinner"}],
            "scenario_events": [
                {"time": 5, "kind": ScenarioEventName.RESTAURANT_ENTRANCE_REOPENED.value,
                 "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
                 "payload": {"event_key": "scenario:restaurant-entrance:reopened:5",
                             "door_id": "restaurant-entrance:corridor-f0:restaurant",
                             "origin_code": "corridor-f0", "destination_code": "restaurant"}},
            ],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 5)
        self.assertEqual(result["people"][0]["location_id"], "corridor-f0")
        self.assertEqual(result["activities"][0]["status"], "running")
        self.assertEqual(result["activities"][0]["route_index"], 1)
        self.assertFalse(any(event["kind"] == ActivityEventName.FAILED.value
                             for event in result["events"]))
        entrance = [edge for edge in result["connections"]
                    if {edge["origin"], edge["destination"]} == {"corridor-f0", "restaurant"}]
        self.assertEqual(len(entrance), 2)
        self.assertTrue(all(not edge["is_locked"] for edge in entrance))

    def test_restaurant_entrance_transition_rejects_wrong_prior_state_and_static_geometry(self):
        expected_door = {"axis": "vertical", "x": 10, "y": 5}

        def transition_state(*, initially_locked, reverse_door):
            return {
                "simulation_time": 4,
                "people": [{"id": "guest-1", "role": "guest", "location_id": "corridor-f0",
                            "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                      "recreation": 0, "danger": 0}}],
                "locations": [
                    {"id": "corridor-f0", "activities": [], "capacities": {},
                     "map_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}},
                    {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1},
                     "map_geometry": {"x": 10, "y": 0, "width": 10, "height": 10}},
                ],
                "connections": [
                    {"origin": "corridor-f0", "destination": "restaurant", "travel_seconds": 10,
                     "door": expected_door, "is_locked": initially_locked},
                    {"origin": "restaurant", "destination": "corridor-f0", "travel_seconds": 10,
                     "door": reverse_door, "is_locked": initially_locked},
                ],
                "activities": [],
                "scenario_events": [{
                    "time": 5, "kind": ScenarioEventName.RESTAURANT_ENTRANCE_SECURED.value,
                    "event_key": "scenario:restaurant-entrance:secured:5",
                    "door_id": "restaurant-entrance:corridor-f0:restaurant",
                    "origin_code": "corridor-f0", "destination_code": "restaurant",
                }],
            }

        invalid_cases = (
            ("already locked", transition_state(initially_locked=True, reverse_door=expected_door)),
            ("mismatched reciprocal geometry",
             transition_state(initially_locked=False,
                              reverse_door={"axis": "vertical", "x": 11, "y": 5})),
        )
        for label, state in invalid_cases:
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    advance_to_next_boundary(state)

    def test_current_time_scenario_event_keeps_same_time_task_publication_boundary_work(self):
        task = {"id": "notice-1", "template_code": StaffWorkName.GUEST_NOTICE_POSTING.value,
                "status": "scheduled", "target_location_id": "reception", "available_at": 0,
                "expires_at": 3_600, "owner_person_id": None, "responses": []}
        state = staff_schedule_snapshot(0, [("staff-manager", StaffScheduleName.DAY_MANAGER)], [task])
        state["locations"] = [{"id": "reception", "activities": [], "capacities": {}}]
        state["scenario_events"] = [{
            "time": 0, "kind": ScenarioEventName.RESTAURANT_MEAL_SERVICE_CLOSED.value,
            "actor_ids": [], "location_id": "restaurant", "causal_event_sequence": None,
            "payload": {"service_code": "restaurant_guest_meals", "effective_at": 0},
        }]

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 0)
        self.assertEqual(result["staff_tasks"][0]["status"], "available")
        publication = next(event for event in result["events"]
                          if event["kind"] == StaffWorkEventName.AVAILABLE.value)
        self.assertEqual(publication["task_id"], "notice-1")
        self.assertEqual(publication["time"], 0)

    def test_guest_meal_attempt_during_outage_fails_before_seat_or_order_commit(self):
        now = 24 * 3_600 + 7 * 3_600
        state = {
            "simulation_time": now,
            "restaurant_meal_service_unavailable_at": 24 * 3_600 + 6 * 3_600 + 55 * 60,
            "people": [{"id": "guest", "role": "guest", "location_id": "restaurant",
                        "traits": {"patience": 0.5}, "needs": {
                            "hunger": 0.8, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}}],
            "locations": [{"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}}],
            "connections": [], "meal_requests": [], "staff_tasks": [],
            "activities": [{"id": 31, "person_id": "guest", "activity_code": "eat",
                            "target_location_id": "restaurant", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 600,
                            "duration_seconds": 600, "created_sequence": 1, "started_at": now,
                            "service_window_code": "breakfast", "wait_reason": ""}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["activities"][0]["status"], "failed")
        failure = next(event for event in result["events"] if event["kind"] == ActivityEventName.FAILED.value)
        self.assertEqual(failure["reason_code"], ActivityFailureReason.MEAL_SERVICE_UNAVAILABLE.value)
        self.assertFalse(any(event["kind"] in (MealServiceEventName.ORDER_PLACED.value,
                                                MealServiceEventName.SEAT_QUEUE_JOINED.value)
                             for event in result["events"]))
        self.assertEqual(result["activities"][0].get("resource_requested_at"), None)

    def test_meal_arrival_creates_one_order_and_waits_for_preparation_without_hunger_relief(self):
        state = {
            "simulation_time": 18 * 3_600,
            "people": [{"id": "guest", "role": "guest", "location_id": "room",
                        "intention": "obtain_food", "needs": {
                            "hunger": 0.8, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}}],
            "locations": [
                {"id": "room", "activities": [], "capacities": {}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 4}},
            ],
            "connections": [{"origin": "room", "destination": "restaurant", "travel_seconds": 3}],
            "activities": [{
                "id": 17, "person_id": "guest", "activity_code": "eat",
                "target_location_id": "restaurant", "route": [{"from": "room", "to": "restaurant",
                                                                     "seconds": 3}],
                "route_index": 0, "stage": "travel", "status": "running",
                "remaining_seconds": 3, "duration_seconds": 600, "created_sequence": 1,
                "service_window_code": MealWindowName.DINNER.value, "wait_reason": "",
            }],
            "meal_requests": [],
        }

        result = advance_to_next_boundary(state)

        activity = result["activities"][0]
        requests = [event for event in result["events"]
                    if event["kind"] == MealServiceEventName.ORDER_PLACED.value]
        self.assertEqual(result["simulation_time"], 18 * 3_600 + 3)
        self.assertEqual(activity["status"], "waiting_resource")
        self.assertEqual(activity["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["activity_id"], 17)
        self.assertEqual(requests[0]["service_window"], MealWindowName.DINNER.value)
        self.assertGreaterEqual(result["people"][0]["needs"]["hunger"], 0.8)
        self.assertLess(result["people"][0]["needs"]["hunger"], 0.801)

    def test_pre_service_meal_wait_ends_at_opening_without_order_or_hunger_relief(self):
        opening = 150
        for route_seconds in (0, 20, 50):
            with self.subTest(route_seconds=route_seconds):
                origin = "restaurant" if route_seconds == 0 else "room"
                route = ([] if route_seconds == 0 else [{
                    "from": "room", "to": "restaurant", "seconds": route_seconds,
                }])
                state = {
                    "simulation_time": 100,
                    "meal_windows": {"lunch": {"start_seconds": opening, "end_seconds": 300}},
                    "people": [{"id": "guest", "role": "guest", "location_id": origin,
                                "traits": {"patience": 0.0}, "needs": {
                                    "hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                                    "recreation": 0.0, "danger": 0.0,
                                }}],
                    "locations": ([{"id": "restaurant", "activities": ["eat"],
                                    "capacities": {"eat": 4}}] if not route else [
                        {"id": "room", "activities": [], "capacities": {}},
                        {"id": "restaurant", "activities": ["eat"],
                         "capacities": {"eat": 4}},
                    ]),
                    "connections": ([] if not route_seconds else [{
                        "origin": "room", "destination": "restaurant",
                        "travel_seconds": route_seconds,
                    }]),
                    "activities": [{
                        "id": 81, "person_id": "guest", "activity_code": "pre_service_meal_wait",
                        "target_location_id": "restaurant", "route": route, "route_index": 0,
                        "stage": "travel" if route else "service", "status": "running",
                        "remaining_seconds": route_seconds, "duration_seconds": 0,
                        "created_sequence": 1, "started_at": 100,
                        "service_window_code": "lunch", "wait_reason": "",
                    }],
                    "meal_requests": [], "meal_preparations": [],
                    "restaurant_table_claims": [],
                }

                result = advance_to_next_boundary(state)
                if route_seconds and route_seconds < opening - 100:
                    self.assertEqual(result["simulation_time"], 100 + route_seconds)
                    self.assertEqual(result["activities"][0]["stage"], "service")
                    self.assertEqual(result["activities"][0]["status"], "running")
                    self.assertFalse(result["meal_requests"])
                    result = advance_to_next_boundary(result)

                self.assertEqual(result["simulation_time"], opening)
                self.assertEqual(result["activities"][0]["status"], "complete")
                self.assertEqual(result["people"][0]["location_id"], "restaurant")
                self.assertFalse(result["meal_requests"])
                self.assertFalse(result["meal_preparations"])
                self.assertFalse(result["restaurant_table_claims"])
                self.assertGreaterEqual(result["people"][0]["needs"]["hunger"], 0.8)
                self.assertFalse(any(event["kind"] in (
                    MealServiceEventName.ORDER_PLACED.value,
                    MealServiceEventName.SEAT_QUEUE_JOINED.value,
                    MealServiceEventName.PREPARATION_STARTED.value,
                    MealServiceEventName.ORDER_READY.value,
                ) for event in result["events"]))

    def test_pre_service_traveller_interrupted_at_service_close_never_orders(self):
        state = {
            "simulation_time": 100,
            "meal_windows": {"lunch": {"start_seconds": 150, "end_seconds": 300}},
            "people": [{"id": "guest", "role": "guest", "location_id": "room",
                        "traits": {"patience": 0.5}, "needs": {
                            "hunger": 0.8, "thirst": 0.0, "fatigue": 0.0,
                            "recreation": 0.0, "danger": 0.0,
                        }}],
            "locations": [{"id": "room", "activities": [], "capacities": {}},
                          {"id": "restaurant", "activities": ["eat"],
                           "capacities": {"eat": 4}}],
            "connections": [{"origin": "room", "destination": "restaurant", "travel_seconds": 250}],
            "activities": [{
                "id": 82, "person_id": "guest", "activity_code": "pre_service_meal_wait",
                "target_location_id": "restaurant",
                "route": [{"from": "room", "to": "restaurant", "seconds": 250}],
                "route_index": 0, "stage": "travel", "status": "running",
                "remaining_seconds": 250, "duration_seconds": 0,
                "created_sequence": 1, "started_at": 100,
                "service_window_code": "lunch", "wait_reason": "",
            }],
            "meal_requests": [], "meal_preparations": [],
            "restaurant_table_claims": [],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 300)
        self.assertEqual(result["activities"][0]["status"], "failed")
        close, = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.WINDOW_CLOSED.value]
        failure, = [event for event in result["events"]
                    if event["kind"] == ActivityEventName.FAILED.value]
        self.assertEqual(close["actor_ids"], ["guest"])
        self.assertEqual(failure["reason_code"], ActivityFailureReason.MEAL_WINDOW_CLOSED.value)
        self.assertFalse(result["meal_requests"])
        self.assertFalse(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                             for event in result["events"]))

    def test_lobby_reading_without_a_declared_scarce_resource_has_no_implicit_queue(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": person_id, "location_id": "lobby", "needs": {
                "hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0}}
                       for person_id in ("p1", "p2")],
            "locations": [{"id": "lobby", "activities": ["read"], "capacities": {}}],
            "connections": [],
            "activities": [{"id": index, "person_id": person_id, "activity_code": "read",
                             "target_location_id": "lobby", "route": [], "route_index": 0,
                             "stage": "service", "status": "running", "remaining_seconds": 1200,
                             "duration_seconds": 1200, "created_sequence": index}
                            for index, person_id in enumerate(("p1", "p2"), start=1)],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 1200)
        self.assertEqual([activity["status"] for activity in result["activities"]], ["complete", "complete"])

    def test_missing_capacity_for_required_seat_resource_is_a_configuration_error(self):
        state = shared_resource_snapshot()
        state["locations"][0]["capacities"] = {}

        with self.assertRaisesRegex(ValueError, "requires a positive declared capacity"):
            advance_to_next_boundary(state)

    def test_pressure_deferral_review_is_a_due_simulation_event_for_only_its_owner(self):
        state = {
            "simulation_time": 10_000,
            "people": [
                {"id": "p1", "location_id": "room-1",
                 "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0},
                 "pressure_deferrals": {"hunger": {"review_at": 10_600, "repeat_count": 2,
                                                     "causal_decision_id": 123}}},
                {"id": "p2", "location_id": "room-2",
                 "needs": {"hunger": 0.1, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
            ],
            "locations": [], "connections": [], "activities": [], "staff_tasks": [],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10_600)
        due = [event for event in result["events"]
               if event["kind"] == PressureDeferralEventName.REVIEW_DUE.value]
        self.assertEqual([(event["person_id"], event["pressure"], event["repeat_count"])
                          for event in due], [("p1", "hunger", 2)])
        self.assertIsNone(result["people"][0]["pressure_deferrals"]["hunger"]["review_at"])

    def test_pressure_deferral_clears_at_review_when_need_is_no_longer_eligible(self):
        state = {
            "simulation_time": 10_000,
            "people": [{"id": "p1", "location_id": "room-1",
                        "needs": {"hunger": 0, "thirst": 0.1, "fatigue": 0, "recreation": 0, "danger": 0},
                        "pressure_deferrals": {"thirst": {"review_at": 10_600, "repeat_count": 1,
                                                            "causal_decision_id": 456}}}],
            "locations": [], "connections": [], "activities": [], "staff_tasks": [],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10_600)
        cleared = [event for event in result["events"]
                   if event["kind"] == PressureDeferralEventName.CLEARED.value]
        self.assertEqual(len(cleared), 1)
        self.assertEqual(cleared[0]["cleared_because"], "pressure_below_offer_threshold")
        self.assertEqual(result["people"][0]["pressure_deferrals"], {})

    def test_task_publication_wakes_on_shift_workers_and_off_shift_volunteers(self):
        task = {"id": "kitchen-preparation:night", "template_code": StaffWorkName.KITCHEN_PREPARATION.value,
                "status": "scheduled", "target_location_id": "kitchen", "available_at": 18 * 3_600,
                "expires_at": 24 * 3_600, "owner_person_id": None,
                "offered_by_person_id": None, "offered_to_person_id": None,
                "offer_expires_at": None, "responses": []}
        state = staff_schedule_snapshot(
            18 * 3_600 - 1,
            [("day-cook", StaffScheduleName.DAY_COOK_LATE),
             ("night-cook", StaffScheduleName.OVERNIGHT_COOK_EARLY),
             ("day-manager", StaffScheduleName.DAY_MANAGER)], [task])
        next(person for person in state["people"] if person["id"] == "night-cook")[
            "supervisor_id"] = "day-manager"

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 18 * 3_600)
        kinds = [event["kind"] for event in result["events"]]
        end_index = kinds.index(StaffScheduleEventName.SHIFT_ENDED.value)
        start_index = kinds.index(StaffScheduleEventName.SHIFT_STARTED.value)
        available_index = kinds.index(StaffWorkEventName.AVAILABLE.value)
        self.assertLess(end_index, start_index)
        self.assertLess(start_index, available_index)
        available = result["events"][available_index]
        self.assertEqual(available["actor_ids"], ["day-cook", "night-cook"])

    def test_same_time_break_transitions_are_stable_and_do_not_wake_people(self):
        state = staff_schedule_snapshot(
            10 * 3_600 - 1,
            [("receptionist", StaffScheduleName.DAY_RECEPTIONIST),
             ("cook", StaffScheduleName.DAY_COOK_EARLY)])

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10 * 3_600)
        self.assertEqual(result["events"], [
            {"kind": StaffScheduleEventName.BREAK_OPENED.value, "time": 10 * 3_600,
             "person_id": "cook", "schedule_code": StaffScheduleName.DAY_COOK_EARLY.value},
            {"kind": StaffScheduleEventName.BREAK_OPENED.value, "time": 10 * 3_600,
             "person_id": "receptionist", "schedule_code": StaffScheduleName.DAY_RECEPTIONIST.value},
        ])

    def test_overnight_break_transitions_cross_midnight_once(self):
        state = staff_schedule_snapshot(
            24 * 3_600 - 1, [("receptionist", StaffScheduleName.OVERNIGHT_RECEPTIONIST)])

        opened = advance_to_next_boundary(state)
        closed = advance_to_next_boundary(opened)

        self.assertEqual(opened["simulation_time"], 24 * 3_600)
        self.assertEqual([event["kind"] for event in opened["events"]],
                         [StaffScheduleEventName.BREAK_OPENED.value])
        self.assertEqual(closed["simulation_time"], 25 * 3_600)
        self.assertEqual([event["kind"] for event in closed["events"]],
                         [StaffScheduleEventName.BREAK_CLOSED.value])

    def test_start_at_shift_boundary_does_not_replay_transition_and_idle_guest_has_no_staff_deadline(self):
        at_shift_start = staff_schedule_snapshot(
            18 * 3_600, [("night-cook", StaffScheduleName.OVERNIGHT_COOK_EARLY)])
        next_break = advance_to_next_boundary(at_shift_start)
        self.assertEqual(next_break["simulation_time"], 20 * 3_600)
        self.assertEqual([event["kind"] for event in next_break["events"]],
                         [StaffScheduleEventName.BREAK_OPENED.value])

        idle_guest = {"simulation_time": 18 * 3_600,
                      "people": [{"id": "guest", "role": "guest", "location_id": "room",
                                  "needs": {"hunger": 0.95, "thirst": 0.95, "fatigue": 0.95,
                                            "recreation": 0.95, "danger": 0.05}}],
                      "locations": [], "connections": [], "activities": []}
        idle_result = advance_to_next_boundary(idle_guest)
        self.assertEqual(idle_result["simulation_time"], 30 * 3_600)
        self.assertIn(HousekeepingDemandEventName.GENERATION_DUE.value,
                      [event["kind"] for event in idle_result["events"]])
        self.assertFalse(idle_result.get("no_future_work", False))

    def test_offer_expiry_returns_reserved_task_to_available_pool_at_deadline(self):
        state = {
            "simulation_time": 100,
            "people": [
                {"id": "head-chef", "role": "staff", "job_code": "head_chef",
                 "location_id": "kitchen", "needs": {"hunger": 0, "thirst": 0,
                 "fatigue": 0, "recreation": 0, "danger": 0}},
                {"id": "cook", "role": "staff", "job_code": "cook",
                 "location_id": "kitchen", "needs": {"hunger": 0, "thirst": 0,
                 "fatigue": 0, "recreation": 0, "danger": 0}},
            ],
            "locations": [{"id": "kitchen", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [],
            "staff_tasks": [{
                "id": "kitchen-preparation:001", "template_code": "kitchen_preparation",
                "status": "offered", "target_location_id": "kitchen", "available_at": 100,
                "expires_at": 1_000, "owner_person_id": None,
                "offered_by_person_id": "head-chef", "offered_to_person_id": "cook",
                "offer_expires_at": 200, "causal_event_sequence": 8, "offer_decision_id": 3,
                "responses": [],
            }],
        }

        result = advance_to_next_boundary(state)

        task = result["staff_tasks"][0]
        self.assertEqual(result["simulation_time"], 200)
        self.assertEqual(task["status"], "available")
        self.assertIsNone(task["offered_by_person_id"])
        self.assertIsNone(task["offered_to_person_id"])
        self.assertIsNone(task["offer_expires_at"])
        self.assertEqual(result["events"], [{
            "kind": StaffWorkEventName.OFFER_EXPIRED.value, "time": 200,
            "person_id": "cook", "actor_ids": ["cook", "head-chef"],
            "task_id": "kitchen-preparation:001", "task_code": "kitchen_preparation",
            "offered_by_person_id": "head-chef", "offered_to_person_id": "cook",
            "outcome": StaffTaskOfferExpiryOutcomeName.RETURNED_TO_AVAILABLE.value,
            "causal_event_sequence": 8, "offer_decision_id": 3, "location_id": "kitchen",
        }])

    def test_offer_expiry_at_task_deadline_expires_task_instead_of_releasing_it(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": person_id, "role": "staff", "job_code": "cook",
                        "location_id": "kitchen", "needs": {"hunger": 0, "thirst": 0,
                        "fatigue": 0, "recreation": 0, "danger": 0}}
                       for person_id in ("chef", "cook")],
            "locations": [{"id": "kitchen", "activities": [], "capacities": {}}],
            "connections": [], "activities": [],
            "staff_tasks": [{
                "id": "kitchen-preparation:001", "template_code": "kitchen_preparation",
                "status": "offered", "target_location_id": "kitchen", "available_at": 100,
                "expires_at": 200, "owner_person_id": None,
                "offered_by_person_id": "chef", "offered_to_person_id": "cook",
                "offer_expires_at": 200, "causal_event_sequence": 8, "responses": [],
            }],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["staff_tasks"][0]["status"], "expired")
        self.assertEqual(result["events"][0]["outcome"], StaffTaskOfferExpiryOutcomeName.TASK_EXPIRED.value)

    def test_simultaneous_local_water_activities_do_not_queue(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": person_id, "location_id": "lounge", "needs": {
                    "hunger": 0.0, "thirst": 0.5, "fatigue": 0.0, "recreation": 0.0}}
                for person_id in ("p1", "p2")
            ],
            "locations": [{"id": "lounge", "activities": ["drink_water"],
                           "capacities": {"drink_water": 2}}],
            "connections": [],
            "activities": [
                {"id": index, "person_id": person_id, "activity_code": "drink_water",
                 "target_location_id": "lounge", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 5,
                 "duration_seconds": 5, "created_sequence": index}
                for index, person_id in enumerate(("p1", "p2"), start=1)
            ],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 5)
        self.assertEqual([activity["status"] for activity in result["activities"]], ["complete", "complete"])
        self.assertTrue(all(person["needs"]["thirst"] < 0.5 for person in result["people"]))

    def test_room_visit_arrival_keeps_other_same_time_completion_and_task_events(self):
        state = {
            "simulation_time": 100,
            "people": [
                {"id": "housekeeper", "role": "staff", "job_code": "housekeeper",
                 "location_id": "corridor", "needs": {
                     "hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
                {"id": "guest", "role": "guest", "location_id": "restaurant",
                 "intention": "obtain_food", "needs": {
                     "hunger": 0.95, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
                {"id": "cook", "role": "staff", "job_code": "cook", "location_id": "kitchen",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0, "danger": 0}},
            ],
            "locations": [
                {"id": "corridor", "activities": [], "capacities": {}},
                {"id": "room-1", "activities": [], "capacities": {}, "party_code": "party-1"},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
                {"id": "kitchen", "activities": [], "capacities": {}},
            ],
            "connections": [],
            "staff_tasks": [
                {"id": "clean-room-1", "template_code": "guest_room_cleaning", "status": "claimed",
                 "target_location_id": "room-1", "available_at": 100, "expires_at": 1000,
                 "owner_person_id": "housekeeper", "responses": []},
                {"id": "kitchen-preparation:002", "template_code": "kitchen_preparation",
                 "status": "scheduled", "target_location_id": "kitchen", "available_at": 110,
                 "expires_at": 200, "owner_person_id": None, "review_at": None, "responses": []},
            ],
            "activities": [
                {"id": 1, "person_id": "housekeeper", "activity_code": "guest_room_cleaning",
                 "staff_task_id": "clean-room-1", "target_location_id": "room-1",
                 "route": [{"to": "room-1", "seconds": 10}], "route_index": 0,
                 "stage": "travel", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 1},
                {"id": 2, "person_id": "guest", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 10, "created_sequence": 2,
                 "service_window_code": "dinner", "wait_reason": ""},
            ],
            "meal_requests": [{"activity_id": 2, "status": "ready", "service_window": "dinner",
                               "service_location_code": "restaurant"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 110)
        self.assertEqual(result["activities"][0]["status"], "waiting_access")
        self.assertEqual(result["activities"][1]["status"], "complete")
        self.assertGreater(result["people"][1]["needs"]["hunger"], 0.2)
        self.assertLess(result["people"][1]["needs"]["hunger"], 0.21)
        self.assertIsNone(result["people"][1]["intention"])
        self.assertEqual(result["staff_tasks"][1]["status"], "available")
        self.assertEqual({event["kind"] for event in result["events"]}, {
            "person_departed", "person_arrived", ActivityEventName.STATE_CHANGED.value,
            RoomVisitEventName.ARRIVED.value, "activity_completed",
            "intention_completed", StaffWorkEventName.AVAILABLE.value,
        })

    def test_pending_room_visit_deadline_is_a_simulation_boundary(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "housekeeper", "role": "staff", "job_code": "housekeeper",
                        "location_id": "room-1", "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                                                 "recreation": 0, "danger": 0}}],
            "locations": [{"id": "room-1", "activities": [], "capacities": {}, "party_code": "party-1"}],
            "connections": [], "activities": [], "staff_tasks": [],
            "room_visit_requests": [{"id": "visit-1", "status": "pending", "deadline_at": 125,
                                      "requester_id": "housekeeper", "activity_id": 1,
                                      "task_id": "clean-1", "target_location_id": "room-1",
                                      "causal_event_sequence": 9}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 125)
        self.assertEqual(result["events"], [{
            "kind": RoomVisitEventName.DEADLINE_REACHED.value, "time": 125,
            "person_id": "housekeeper", "activity_id": 1, "task_id": "clean-1",
            "request_id": "visit-1", "location_id": "room-1", "causal_event_sequence": 9,
        }])

    def test_housekeeper_stops_at_occupied_room_door_before_cleaning(self):
        state = {
            "simulation_time": 100,
            "people": [
                {"id": "housekeeper", "role": "staff", "job_code": "housekeeper",
                 "location_id": "corridor", "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                                           "recreation": 0, "danger": 0}},
                {"id": "guest", "role": "guest", "location_id": "room-1",
                 "needs": {"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0,
                           "danger": 0}},
            ],
            "locations": [
                {"id": "corridor", "activities": [], "capacities": {}, "party_code": None},
                {"id": "room-1", "activities": [], "capacities": {}, "party_code": "party-1"},
            ],
            "connections": [],
            "activities": [{"id": 1, "person_id": "housekeeper",
                            "activity_code": "guest_room_cleaning", "target_location_id": "room-1",
                            "staff_task_id": "clean-room-1", "route": [{"to": "room-1", "seconds": 10}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 10, "duration_seconds": 600, "created_sequence": 1}],
            "staff_tasks": [{"id": "clean-room-1", "template_code": "guest_room_cleaning",
                             "status": "claimed", "target_location_id": "room-1", "available_at": 0,
                             "expires_at": 1000, "owner_person_id": "housekeeper", "review_at": None,
                             "responses": []}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 110)
        self.assertEqual(result["people"][0]["location_id"], "room-1")
        self.assertEqual(result["activities"][0]["status"], "waiting_access")
        self.assertEqual(result["staff_tasks"][0]["status"], "claimed")
        self.assertEqual([event["kind"] for event in result["events"]], [
            "person_departed", "person_arrived", ActivityEventName.STATE_CHANGED.value,
            ActivityEventName.STATE_CHANGED.value, RoomVisitEventName.ARRIVED.value,
        ])

    def test_deferred_work_reopens_only_its_person_at_the_declared_review_time(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "cook-1", "role": "staff", "job_code": "cook",
                        "location_id": "kitchen", "needs": {
                            "hunger": 0.0, "thirst": 0.0, "fatigue": 0.0,
                            "recreation": 0.0, "danger": 0.0}}],
            "locations": [{"id": "kitchen", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [],
            "staff_tasks": [{
                "id": "kitchen-preparation:001", "template_code": "kitchen_preparation",
                "status": "available", "target_location_id": "kitchen", "available_at": 0,
                "expires_at": 1000, "owner_person_id": None, "review_at": None,
                "responses": [{"person_id": "cook-1", "deferred_until": 10,
                               "causal_decision_id": 42}],
            }],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual(result["events"], [{
            "kind": StaffWorkEventName.REVIEW_DUE.value, "time": 10, "person_id": "cook-1",
            "task_id": "kitchen-preparation:001", "task_code": "kitchen_preparation",
            "causal_decision_id": 42, "location_id": "kitchen",
        }])

    def test_quick_water_activity_completes_and_clears_thirst(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "guest-1", "role": "guest", "location_id": "room-1",
                        "needs": {"hunger": 0, "thirst": 0.7, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}],
            "locations": [{"id": "room-1", "activities": ["drink_water"],
                           "capacities": {"drink_water": 100}, "party_code": "party-1"}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "guest-1", "activity_code": "drink_water",
                            "target_location_id": "room-1", "route": [], "route_index": 0,
                            "stage": "activity", "status": "running", "remaining_seconds": 5,
                            "duration_seconds": 5, "created_sequence": 1}],
            "staff_tasks": [],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 105)
        self.assertEqual(result["people"][0]["needs"]["thirst"], 0)
        self.assertEqual(result["activities"][0]["status"], "complete")

    def test_interrupted_staff_work_preserves_ownership_and_remaining_duration(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "housekeeper-1", "role": "staff", "job_code": "housekeeper",
                        "location_id": "room", "needs": {
                            "hunger": 0.0, "thirst": 0.0, "fatigue": 0.0,
                            "recreation": 0.0, "danger": 0.0}}],
            "locations": [{"id": "room", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "housekeeper-1", "activity_code": "guest_room_cleaning",
                            "target_location_id": "room", "staff_task_id": "guest-room-cleaning:001",
                            "route": [], "route_index": 0, "stage": "service", "status": "running",
                            "remaining_seconds": 1800, "duration_seconds": 1800, "created_sequence": 1}],
            "staff_tasks": [{
                "id": "guest-room-cleaning:001", "template_code": "guest_room_cleaning",
                "status": "claimed", "target_location_id": "room", "available_at": 0,
                "expires_at": 1000, "owner_person_id": "housekeeper-1", "review_at": None,
                "responses": [],
            }],
            "interruptions": [{"time": 5, "sequence": 1, "person_id": "housekeeper-1", "reason": "urgent_need"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 5)
        self.assertEqual(result["activities"][0]["status"], "interrupted")
        self.assertEqual(result["activities"][0]["remaining_seconds"], 1795)
        self.assertEqual(result["staff_tasks"][0]["status"], "paused")
        self.assertEqual(result["staff_tasks"][0]["owner_person_id"], "housekeeper-1")
        paused = next(event for event in result["events"] if event["kind"] == StaffWorkEventName.PAUSED.value)
        self.assertEqual(paused["task_id"], "guest-room-cleaning:001")
        self.assertEqual(paused["activity_id"], 1)
        self.assertFalse(any(event["kind"] == StaffWorkEventName.COMPLETED.value for event in result["events"]))

    def test_missing_activity_offering_fails_at_current_time_without_success_effect(self):
        state = {
            "simulation_time": 300,
            "people": [{"id": "p1", "location_id": "restaurant", "needs": {
                "hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}}],
            "locations": [{"id": "restaurant", "activities": [], "capacities": {"eat": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "eat",
                            "target_location_id": "restaurant", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 600,
                            "duration_seconds": 600, "created_sequence": 1,
                            "resource_requested_at": 123}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 300)
        self.assertEqual(result["activities"][0]["status"], "failed")
        self.assertIsNone(result["activities"][0]["resource_requested_at"])
        self.assertEqual(result["people"][0]["needs"]["hunger"], 0.8)
        self.assertEqual(result["events"], [{
            "kind": "activity_failed", "time": 300, "person_id": "p1", "activity_id": 1,
            "activity_code": "eat", "location_id": "restaurant",
            "reason_code": ActivityFailureReason.OFFERING_UNAVAILABLE.value,
        }])

    def test_activity_fails_at_destination_after_recorded_travel_when_offering_is_unavailable(self):
        state = {
            "simulation_time": 300,
            "people": [{"id": "p1", "location_id": "room", "needs": {
                "hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}}],
            "locations": [{"id": "room", "activities": [], "capacities": {}},
                          {"id": "restaurant", "activities": [], "capacities": {"eat": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "eat",
                            "target_location_id": "restaurant", "route": [{"to": "restaurant", "seconds": 5}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 5, "duration_seconds": 600, "created_sequence": 1}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 305)
        self.assertEqual(result["people"][0]["location_id"], "restaurant")
        self.assertEqual(result["activities"][0]["status"], "failed")
        self.assertEqual([event["kind"] for event in result["events"]], [
            "person_departed", "person_arrived", ActivityEventName.STATE_CHANGED.value,
            "activity_failed",
        ])
        self.assertEqual(result["events"][-1]["time"], 305)
        self.assertGreater(result["people"][0]["needs"]["hunger"], 0.8)

    def test_interruption_while_waiting_for_resource_preserves_service_and_queue_order(self):
        state = shared_resource_snapshot()
        state["people"].append({
            "id": "p3", "location_id": "lounge",
            "traits": {"patience": 0.5},
            "needs": {"hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0},
        })
        state["activities"].append({
            "id": 3, "person_id": "p3", "activity_code": "eat", "target_location_id": "lounge",
            "route": [], "route_index": 0, "stage": "service", "status": "waiting_resource",
            "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 3,
            "service_window_code": "dinner", "wait_reason": "seating",
        })
        state["activities"][1].update(
            wait_reason=ActivityWaitReasonName.SEATING.value,
            resource_requested_at=0,
        )
        state["interruptions"] = [{"time": 5, "sequence": 1, "person_id": "p2", "reason": "urgent_need"}]

        observed_resources = []

        class ObservedResource(simpy.Resource):
            def __init__(self, env, capacity=1):
                super().__init__(env, capacity)
                observed_resources.append(self)

        queue_observed = advance_to_next_boundary(state)
        self.assertEqual(queue_observed["simulation_time"], 0)
        self.assertEqual(queue_observed["interruptions"], state["interruptions"])
        self.assertEqual([event["kind"] for event in queue_observed["events"]], [
            MealServiceEventName.SEAT_QUEUE_JOINED.value,
        ])

        with patch("world.engine.simpy.Resource", ObservedResource):
            interrupted = advance_to_next_boundary(queue_observed)
        activities = {item["id"]: item for item in interrupted["activities"]}
        self.assertEqual(interrupted["simulation_time"], 5)
        self.assertEqual(activities[2]["status"], "interrupted")
        self.assertEqual(activities[2]["remaining_seconds"], 10)
        self.assertIsNone(activities[2]["resource_requested_at"])
        self.assertEqual(activities[3]["resource_requested_at"], 0)
        self.assertEqual(activities[3]["wait_reason"], ActivityWaitReasonName.SEATING.value)
        self.assertEqual(len(observed_resources), 1)
        self.assertEqual(observed_resources[0].count, 1)
        self.assertEqual(len(observed_resources[0].queue), 1)

        released = advance_to_next_boundary(interrupted)
        activities = {item["id"]: item for item in released["activities"]}
        self.assertEqual(released["simulation_time"], 10)
        self.assertEqual(activities[3]["status"], "waiting_resource")
        self.assertEqual(activities[3]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[3]["remaining_seconds"], 10)

    def test_existing_resource_holder_precedes_earlier_created_waiter_after_rebuild(self):
        state = shared_resource_snapshot()
        state["simulation_time"] = 100
        waiter, holder = state["activities"]
        waiter.update(status="waiting_resource", remaining_seconds=10, resource_requested_at=90)
        holder.update(status="running", remaining_seconds=4, resource_requested_at=80)
        state["meal_requests"] = [{"activity_id": holder["id"], "status": "ready",
                                   "service_window": "dinner", "service_location_code": "lounge"}]

        result = advance_to_next_boundary(state)

        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(result["simulation_time"], 104)
        self.assertEqual(activities[holder["id"]]["status"], "complete")
        self.assertIsNone(activities[holder["id"]]["resource_requested_at"])
        self.assertEqual(activities[waiter["id"]]["status"], "waiting_resource")
        self.assertEqual(activities[waiter["id"]]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[waiter["id"]]["remaining_seconds"], 10)
        self.assertEqual(activities[waiter["id"]]["resource_requested_at"], 104)
        order = next(event for event in result["events"]
                     if event["kind"] == MealServiceEventName.ORDER_PLACED.value)
        self.assertEqual(order["time"], 104)
        self.assertEqual(order["queue_entered_at"], 90)

    def test_same_time_arrivals_use_activity_creation_sequence_as_queue_tiebreak(self):
        state = shared_resource_snapshot()
        state["meal_requests"] = []
        state["people"][0]["location_id"] = "corridor"
        state["people"][1]["location_id"] = "corridor"
        state["locations"].append({"id": "corridor", "activities": [], "capacities": {}})
        for activity in state["activities"]:
            activity.update(route=[{"to": "lounge", "seconds": 5}], route_index=0,
                            stage="travel", status="running", remaining_seconds=5,
                            duration_seconds=10, resource_requested_at=None)

        arrivals = advance_to_next_boundary(state)

        activities = {item["id"]: item for item in arrivals["activities"]}
        self.assertEqual(arrivals["simulation_time"], 5)
        self.assertEqual([event["person_id"] for event in arrivals["events"]
                          if event["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value], ["p2"])
        self.assertEqual([event["person_id"] for event in arrivals["events"]
                          if event["kind"] == "person_arrived"], ["p1", "p2"])
        self.assertEqual(activities[1]["status"], "waiting_resource")
        self.assertEqual(activities[1]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[2]["status"], "waiting_resource")
        self.assertEqual(activities[2]["resource_requested_at"], 5)

        arrivals["meal_requests"][0]["status"] = "ready"
        service = advance_to_next_boundary(arrivals)
        activities = {item["id"]: item for item in service["activities"]}
        self.assertEqual(service["simulation_time"], 15)
        self.assertEqual(activities[1]["status"], "complete")
        self.assertEqual(activities[2]["status"], "waiting_resource")
        self.assertEqual(activities[2]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[2]["remaining_seconds"], 10)

    def test_seat_remains_claimed_through_preparation_and_eating_before_waiter_orders(self):
        now = 18 * 3_600
        state = {
            "simulation_time": now,
            "people": [{"id": person_id, "role": role, "job_code": job,
                        "location_id": location,
                        "traits": {"patience": 0.5},
                        "needs": {"hunger": 0.8, "thirst": 0, "fatigue": 0,
                                  "recreation": 0, "danger": 0}}
                       for person_id, role, job, location in (
                           ("guest-1", "guest", None, "restaurant"),
                           ("guest-2", "guest", None, "restaurant"),
                           ("cook", "staff", "cook", "kitchen"))],
            "locations": [{"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
                          {"id": "kitchen", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "guest-1", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "remaining_seconds": 10,
                 "duration_seconds": 10, "created_sequence": 1, "started_at": now,
                 "service_window_code": "dinner", "wait_reason": "meal_preparation",
                 "resource_requested_at": now},
                {"id": 2, "person_id": "guest-2", "activity_code": "eat",
                 "target_location_id": "restaurant", "route": [], "route_index": 0,
                 "stage": "service", "status": "waiting_resource", "remaining_seconds": 10,
                 "duration_seconds": 10, "created_sequence": 2, "started_at": now,
                 "service_window_code": "dinner", "wait_reason": "seating",
                 "resource_requested_at": now},
                {"id": 3, "person_id": "cook", "activity_code": "kitchen_preparation",
                 "target_location_id": "kitchen", "staff_task_id": "prep-1", "route": [],
                 "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 5, "duration_seconds": 5, "created_sequence": 3,
                 "started_at": now},
            ],
            "meal_requests": [{"activity_id": "1", "status": "preparing",
                               "service_window": "dinner", "service_location_code": "restaurant"}],
            "meal_preparations": [{"id": "prep-1", "sequence": 1, "task_id": "prep-1",
                                   "activity_id": "1", "person_id": "guest-1",
                                   "cook_person_id": "cook", "location_id": "restaurant",
                                   "slot_number": 1, "status": "preparing",
                                   "remaining_seconds": 5, "due_at": now + 5,
                                   "duration_seconds": 5}],
            "staff_tasks": [{"id": "prep-1", "template_code": "kitchen_preparation",
                             "status": "claimed", "target_location_id": "kitchen",
                             "available_at": now, "expires_at": now + 3_600,
                             "owner_person_id": "cook"}],
        }

        prepared = advance_to_next_boundary(state)
        prepared["meal_requests"][0]["status"] = "ready"
        prepared["activities"] = [item for item in prepared["activities"] if item["id"] != 3]
        prepared["staff_tasks"] = []
        result = advance_to_next_boundary(prepared)

        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(result["simulation_time"], now + 15,
                         msg=f"events={result['events']!r}; activities={result['activities']!r}")
        self.assertEqual(activities[1]["status"], "complete")
        self.assertEqual(activities[2]["status"], "waiting_resource")
        self.assertEqual(activities[2]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[2]["resource_requested_at"], now + 15)
        orders = [event for event in result["events"] if event["kind"] == MealServiceEventName.ORDER_PLACED.value]
        self.assertEqual([(event["person_id"], event["time"]) for event in orders],
                         [("guest-2", now + 15)])

    def test_new_seat_wait_emits_owner_queue_observation_at_the_join_boundary(self):
        now = 18 * 3_600
        state = shared_resource_snapshot()
        state["simulation_time"] = now
        state["activities"][0].update(remaining_seconds=600, duration_seconds=600)
        state["activities"][1].update(remaining_seconds=600, duration_seconds=600)

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], now)
        joined = [event for event in result["events"]
                  if event["kind"] == MealServiceEventName.SEAT_QUEUE_JOINED.value]
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0]["person_id"], "p2")
        self.assertEqual(joined[0]["people_ahead"], 0)
        waiter = next(item for item in result["activities"] if item["id"] == 2)
        self.assertEqual(waiter["status"], "waiting_resource")
        self.assertEqual(waiter["wait_reason"], ActivityWaitReasonName.SEATING.value)
        self.assertEqual(waiter["resource_requested_at"], now)
        self.assertFalse(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                             and event.get("person_id") == "p2" for event in result["events"]))

    def test_impatient_diner_times_out_without_order_and_reconsiders_at_patience_deadline(self):
        now = 18 * 3_600
        state = shared_resource_snapshot()
        state["simulation_time"] = now
        state["people"][1]["traits"]["patience"] = 0.0
        state["activities"][0].update(remaining_seconds=600, duration_seconds=600)
        state["activities"][1].update(remaining_seconds=600, duration_seconds=600)
        queued = advance_to_next_boundary(state)

        result = advance_to_next_boundary(queued)

        self.assertEqual(result["simulation_time"], now + 300)
        waiter = next(item for item in result["activities"] if item["id"] == 2)
        self.assertEqual(waiter["status"], "interrupted")
        self.assertIsNone(waiter["resource_requested_at"])
        self.assertFalse(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                             and event.get("person_id") == "p2" for event in result["events"]))
        expired = [event for event in result["events"]
                   if event["kind"] == MealServiceEventName.SEAT_WAIT_EXPIRED.value]
        self.assertEqual([(event["person_id"], event["deadline_at"]) for event in expired],
                         [("p2", now + 300)])
        self.assertEqual(expired[0]["reason_code"],
                         ActivityInterruptionReasonName.MEAL_SEAT_PATIENCE_EXPIRED.value)
        self.assertEqual(expired[0]["requested_at"], now)
        self.assertEqual(expired[0]["service_window_code"], MealWindowName.DINNER.value)

    def test_rebuilt_seat_wait_keeps_its_original_patience_deadline(self):
        now = 18 * 3_600
        state = shared_resource_snapshot()
        state["simulation_time"] = now
        state["people"][1]["traits"]["patience"] = 0.0
        state["people"].append({
            "id": "p3", "location_id": "lounge", "traits": {"patience": 0.5},
            "needs": {"hunger": 0, "thirst": 0, "fatigue": 0, "recreation": 0},
        })
        state["locations"][0]["activities"].append("read")
        state["locations"][0]["capacities"]["read"] = 2
        state["activities"][0].update(remaining_seconds=600, duration_seconds=600)
        state["activities"][1].update(remaining_seconds=600, duration_seconds=600)
        state["activities"].append({
            "id": 3, "person_id": "p3", "activity_code": "read", "target_location_id": "lounge",
            "route": [], "route_index": 0, "stage": "service", "status": "running",
            "remaining_seconds": 600, "duration_seconds": 600, "created_sequence": 3,
        })
        state["interruptions"] = [{
            "time": now + 100, "sequence": 1, "person_id": "p3", "reason": "urgent_need",
        }]

        joined = advance_to_next_boundary(state)
        interrupted = advance_to_next_boundary(joined)
        expired = advance_to_next_boundary(interrupted)

        self.assertEqual(joined["simulation_time"], now)
        self.assertEqual(interrupted["simulation_time"], now + 100)
        self.assertEqual(expired["simulation_time"], now + 300)
        wait_event = next(event for event in expired["events"]
                          if event["kind"] == MealServiceEventName.SEAT_WAIT_EXPIRED.value)
        self.assertEqual(wait_event["deadline_at"], now + 300)

    def test_seat_grant_wins_tie_with_patience_timeout(self):
        now = 18 * 3_600
        state = shared_resource_snapshot()
        state["simulation_time"] = now
        state["people"][1]["traits"]["patience"] = 0.0
        state["activities"][0].update(remaining_seconds=300, duration_seconds=600)
        state["activities"][1].update(remaining_seconds=600, duration_seconds=600)
        queued = advance_to_next_boundary(state)

        result = advance_to_next_boundary(queued)

        waiter = next(item for item in result["activities"] if item["id"] == 2)
        self.assertEqual(result["simulation_time"], now + 300)
        self.assertEqual(waiter["status"], "waiting_resource")
        self.assertEqual(waiter["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertTrue(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                            and event.get("person_id") == "p2" for event in result["events"]))
        self.assertFalse(any(event["kind"] == MealServiceEventName.SEAT_WAIT_EXPIRED.value
                             for event in result["events"]))

    def test_meal_window_closing_precedes_a_simultaneous_seat_release(self):
        for window in (MealWindowName.BREAKFAST, MealWindowName.LUNCH, MealWindowName.DINNER):
            with self.subTest(window=window.value):
                closing = MEAL_SERVICE_WINDOWS[window].end_seconds
                seated = shared_resource_snapshot()
                seated["simulation_time"] = closing - 1
                seated["people"][1]["location_id"] = "lounge"
                seated["people"][1]["traits"]["patience"] = 0.0
                seated["activities"][0].update(status="running", remaining_seconds=1,
                                               started_at=closing - 600,
                                               resource_requested_at=closing - 600,
                                               service_window_code=window.value)
                seated["activities"][1].update(status="waiting_resource", remaining_seconds=10,
                                               started_at=closing - 300,
                                               resource_requested_at=closing - 300,
                                               wait_reason=ActivityWaitReasonName.SEATING.value,
                                               service_window_code=window.value)
                seated["meal_requests"] = [{
                    "activity_id": 1, "status": "ready", "service_window": window.value,
                    "service_location_code": "lounge", "seat_claimed_at": closing - 600,
                }]

                result = advance_to_next_boundary(seated)

                activities = {item["id"]: item for item in result["activities"]}
                self.assertEqual(result["simulation_time"], closing)
                self.assertEqual(activities[1]["status"], "complete")
                self.assertEqual(activities[2]["status"], "failed")
                failure = next(event for event in result["events"]
                               if event["kind"] == ActivityEventName.FAILED.value
                               and event["activity_id"] == 2)
                self.assertEqual(failure["reason_code"], ActivityFailureReason.MEAL_WINDOW_CLOSED.value)
                self.assertFalse(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                                     and event["activity_id"] == 2 for event in result["events"]))

    def test_staff_break_closing_precedes_a_simultaneous_seat_release(self):
        schedule_code = StaffScheduleName.DAY_COOK_EARLY
        closing = STAFF_SCHEDULE_DEFINITIONS[schedule_code].break_end_seconds
        state = shared_resource_snapshot()
        state["simulation_time"] = closing - 1
        state["locations"][0]["capacities"]["eat"] = 1
        for person in state["people"]:
            person.update(role="staff", staff_schedule_code=schedule_code.value,
                          job_code=STAFF_SCHEDULE_DEFINITIONS[schedule_code].job_code.value)
        state["activities"][0].update(
            status="running", remaining_seconds=1, started_at=closing - 600,
            resource_requested_at=closing - 600, service_window_code=MealWindowName.STAFF_BREAK.value,
        )
        state["activities"][1].update(
            status="waiting_resource", remaining_seconds=600, started_at=closing - 300,
            resource_requested_at=closing - 300, wait_reason=ActivityWaitReasonName.SEATING.value,
            service_window_code=MealWindowName.STAFF_BREAK.value,
        )
        state["meal_requests"] = [{
            "activity_id": 1, "status": MealRequestStatusName.READY.value,
            "service_window": MealWindowName.STAFF_BREAK.value,
            "service_location_code": "staff-room", "seat_claimed_at": closing - 600,
        }]

        result = advance_to_next_boundary(state)

        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(result["simulation_time"], closing)
        self.assertEqual(activities[1]["status"], "complete")
        self.assertEqual(activities[2]["status"], "failed")
        failure = next(event for event in result["events"]
                       if event["kind"] == ActivityEventName.FAILED.value
                       and event["activity_id"] == 2)
        self.assertEqual(failure["reason_code"], ActivityFailureReason.MEAL_WINDOW_CLOSED.value)
        self.assertFalse(any(event["kind"] == MealServiceEventName.ORDER_PLACED.value
                             and event["activity_id"] == 2 for event in result["events"]))

    def test_resource_capacity_restores_first_two_requests_and_keeps_next_waiter_queued(self):
        state = shared_resource_snapshot()
        state["simulation_time"] = 100
        state["locations"][0]["capacities"]["eat"] = 2
        state["people"].append({"id": "p3", "location_id": "lounge", "needs": {
            "hunger": 0.8, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0,
        }, "traits": {"patience": 0.5}})
        first, second = state["activities"]
        first.update(status="running", remaining_seconds=5, resource_requested_at=80)
        second.update(status="running", remaining_seconds=7, resource_requested_at=81)
        state["activities"].append({
            "id": 3, "person_id": "p3", "activity_code": "eat", "target_location_id": "lounge",
            "route": [], "route_index": 0, "stage": "service", "status": "waiting_resource",
            "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 3,
            "resource_requested_at": 82, "service_window_code": "dinner", "wait_reason": "seating",
        })
        state["meal_requests"].append({"activity_id": 2, "status": "ready",
                                       "service_window": "dinner", "service_location_code": "lounge"})

        result = advance_to_next_boundary(state)

        activities = {item["id"]: item for item in result["activities"]}
        self.assertEqual(result["simulation_time"], 105)
        self.assertEqual(activities[first["id"]]["status"], "complete")
        self.assertEqual(activities[second["id"]]["status"], "running")
        self.assertEqual(activities[second["id"]]["remaining_seconds"], 2)
        self.assertEqual(activities[3]["status"], "waiting_resource")
        self.assertEqual(activities[3]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[3]["remaining_seconds"], 10)

    def test_interruption_during_travel_preserves_origin_and_active_leg_time(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "p1", "location_id": "room", "needs": {
                "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}}],
            "locations": [{"id": "room", "activities": [], "capacities": {}},
                          {"id": "corridor", "activities": [], "capacities": {}},
                          {"id": "lounge", "activities": ["read"], "capacities": {"read": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "read",
                            "target_location_id": "lounge",
                            "route": [{"to": "corridor", "seconds": 10},
                                      {"to": "lounge", "seconds": 20}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 10, "duration_seconds": 1_200, "created_sequence": 1}],
            "interruptions": [{"time": 105, "sequence": 1, "person_id": "p1", "reason": "urgent_need"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 105)
        self.assertEqual(result["people"][0]["location_id"], "room")
        self.assertEqual(result["activities"][0]["status"], "interrupted")
        self.assertEqual(result["activities"][0]["remaining_seconds"], 5)

    def test_completion_clears_supported_intention_and_records_the_reason(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "room", "intention": "recreation",
                        "needs": {"hunger": 0.0, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.55}}],
            "locations": [{"id": "room", "activities": ["read"], "capacities": {"read": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "read",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 1_200,
                            "duration_seconds": 1_200, "created_sequence": 1}],
        }

        result = advance_to_next_boundary(state)

        self.assertIsNone(result["people"][0]["intention"])
        completion = next(event for event in result["events"] if event["kind"] == "intention_completed")
        self.assertEqual(completion["activity_id"], 1)
        self.assertEqual(completion["intention"], "recreation")
        self.assertLess(completion["pressure_value"], completion["threshold"])

    def test_rest_applies_its_ongoing_rate_through_the_completion_boundary(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "room", "intention": "rest", "needs": {
                "hunger": 0, "thirst": 0, "fatigue": 0.8, "recreation": 0}}],
            "locations": [{"id": "room", "activities": ["rest"], "capacities": {"rest": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "rest",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 1_200,
                            "duration_seconds": 1_200, "created_sequence": 1}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 1_200)
        self.assertEqual(result["activities"][0]["status"], "complete")
        self.assertAlmostEqual(result["people"][0]["needs"]["fatigue"], 0.465, places=9)
        self.assertEqual(result["people"][0]["intention"], "rest")

    def test_sleep_accumulates_other_needs_and_completes_at_its_frozen_wake_time(self):
        duration = 6 * 3_600
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "role": "guest", "party_code": "party-a",
                        "location_id": "room", "intention": "rest", "needs": {
                            "hunger": 0.29, "thirst": 0.24, "fatigue": 0.8,
                            "recreation": 0.44}}],
            "locations": [{"id": "room", "activities": ["sleep"], "capacities": {"sleep": 3},
                           "party_code": "party-a", "sleeping_capacity": 3}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "sleep",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": duration,
                            "duration_seconds": duration, "created_sequence": 1}],
        }

        result = state
        boundaries = 0
        elapsed_events = []
        while result["activities"][0]["status"] == "running":
            result = advance_to_next_boundary(result)
            elapsed_events.extend(result["events"])
            boundaries += 1
            self.assertLess(boundaries, 20)

        self.assertEqual(result["simulation_time"], duration)
        self.assertEqual(result["activities"][0]["status"], "complete")
        self.assertAlmostEqual(result["people"][0]["needs"]["fatigue"], 0.578, places=9)
        for pressure in ("hunger", "thirst", "recreation"):
            self.assertGreater(result["people"][0]["needs"][pressure], state["people"][0]["needs"][pressure])
        self.assertTrue(any(event["kind"] == "pressure_threshold_reached"
                            for event in elapsed_events))
        self.assertFalse(any(event["kind"] == "activity_interrupted" for event in result["events"]))
        completion = next(event for event in result["events"] if event["kind"] == "activity_completed")
        self.assertEqual(completion["person_id"], "p1")
        self.assertEqual(completion["activity_code"], "sleep")

    def test_staff_sleep_crosses_shift_start_without_clock_interruption(self):
        start = 22 * 3_600
        shift_start = 30 * 3_600
        duration = 9 * 3_600
        state = staff_schedule_snapshot(start, [("manager", StaffScheduleName.DAY_MANAGER)])
        state["people"][0]["location_id"] = "staff-room"
        state["people"][0]["needs"] = {
            "hunger": 0.1, "thirst": 0.1, "fatigue": 0.8,
            "recreation": 0.1, "danger": 0.0,
        }
        state["locations"] = [{"id": "staff-room", "activities": ["sleep"],
                               "capacities": {"sleep": 2}, "sleeping_capacity": 2}]
        state["activities"] = [{
            "id": 1, "person_id": "manager", "activity_code": "sleep",
            "target_location_id": "staff-room", "route": [], "route_index": 0,
            "stage": "service", "status": "running", "remaining_seconds": duration,
            "duration_seconds": duration, "created_sequence": 1, "started_at": start,
        }]

        while state["simulation_time"] < shift_start:
            state = advance_to_next_boundary(state)

        shift_event = next(event for event in state["events"]
                           if event["kind"] == StaffScheduleEventName.SHIFT_STARTED.value
                           and event["person_id"] == "manager")
        self.assertEqual(shift_event["time"], shift_start)
        self.assertEqual(state["activities"][0]["status"], "running")
        self.assertEqual(state["activities"][0]["remaining_seconds"], duration - (shift_start - start))
        self.assertFalse(any(event["kind"] == "activity_interrupted" for event in state["events"]))

        completed = advance_to_next_boundary(state)

        self.assertEqual(completed["simulation_time"], start + duration)
        self.assertEqual(completed["activities"][0]["status"], "complete")
        self.assertFalse(any(event["kind"] == "activity_interrupted" for event in completed["events"]))

    def test_rest_has_no_shared_queue_without_a_declared_scarce_resource(self):
        state = shared_resource_snapshot()
        state["people"][0]["needs"]["fatigue"] = 0.8
        state["people"][1]["needs"]["fatigue"] = 0.5
        state["locations"][0]["activities"] = ["rest"]
        state["locations"][0]["capacities"] = {"rest": 1}
        for activity in state["activities"]:
            activity["activity_code"] = "rest"
            activity["duration_seconds"] = 1_200
            activity["remaining_seconds"] = 1_200

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 1_200)
        self.assertEqual(result["activities"][0]["status"], "complete")
        self.assertEqual(result["activities"][1]["status"], "complete")
        self.assertAlmostEqual(result["people"][1]["needs"]["fatigue"], 0.165, places=9)

    def test_negative_net_activity_rate_suppresses_pressure_threshold_wakeup(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "room", "needs": {
                "hunger": 0, "thirst": 0, "fatigue": 0.449, "recreation": 0}}],
            "locations": [{"id": "room", "activities": ["rest"], "capacities": {"rest": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "rest",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 1_200,
                            "duration_seconds": 1_200, "created_sequence": 1}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 1_200)
        self.assertFalse(any(event["kind"] == "pressure_threshold_reached"
                             and event["pressure"] == "fatigue" for event in result["events"]))

    def test_interrupted_rest_accrues_rate_until_interruption_without_completion_effect(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "room", "intention": "rest", "needs": {
                "hunger": 0, "thirst": 0, "fatigue": 0.8, "recreation": 0}}],
            "locations": [{"id": "room", "activities": ["rest"], "capacities": {"rest": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "rest",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 1_200,
                            "duration_seconds": 1_200, "created_sequence": 1}],
            "interruptions": [{"time": 600, "sequence": 1, "person_id": "p1", "reason": "alarm"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 600)
        self.assertEqual(result["activities"][0]["status"], "interrupted")
        self.assertAlmostEqual(result["people"][0]["needs"]["fatigue"], 0.7825, places=9)
        self.assertEqual(result["people"][0].get("intention"), "rest")

    def test_rest_does_not_reduce_fatigue_while_travelling(self):
        state = {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "corridor", "needs": {
                "hunger": 0, "thirst": 0, "fatigue": 0.8, "recreation": 0}}],
            "locations": [{"id": "corridor", "activities": [], "capacities": {}},
                          {"id": "room", "activities": ["rest"], "capacities": {"rest": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "rest",
                            "target_location_id": "room", "route": [{"to": "room", "seconds": 600}],
                            "route_index": 0, "stage": "travel", "status": "running",
                            "remaining_seconds": 600, "duration_seconds": 1_200,
                            "created_sequence": 1}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 600)
        self.assertEqual(result["people"][0]["location_id"], "room")
        self.assertAlmostEqual(result["people"][0]["needs"]["fatigue"], 0.805833333333, places=9)

    def test_need_growth_is_invariant_to_boundaries_from_unrelated_activities(self):
        def snapshot_with_completion_times(completion_times):
            people = [{"id": "p-target", "location_id": "room", "needs": {
                "hunger": 0.1, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}}]
            activities = []
            for index, seconds in enumerate(completion_times):
                person_id = f"p-{index:03d}"
                people.append({"id": person_id, "location_id": "room", "needs": {
                    "hunger": 0.0, "thirst": 0.0, "fatigue": 0.0, "recreation": 0.0}})
                activities.append({"id": index + 1, "person_id": person_id,
                                   "activity_code": "read", "target_location_id": "room",
                                   "route": [], "route_index": 0, "stage": "service", "status": "running",
                                   "remaining_seconds": seconds, "duration_seconds": seconds,
                                   "created_sequence": index + 1})
            return {"simulation_time": 0, "people": people,
                    "locations": [{"id": "room", "activities": ["read"], "capacities": {"read": 100}}],
                    "connections": [], "activities": activities}

        one_boundary = advance_to_next_boundary(snapshot_with_completion_times([3_600]))
        partitioned = snapshot_with_completion_times(range(60, 3_601, 60))
        while partitioned["simulation_time"] < 3_600:
            partitioned = advance_to_next_boundary(partitioned)

        whole_hour_pressure = next(person["needs"]["hunger"] for person in one_boundary["people"]
                                   if person["id"] == "p-target")
        partitioned_pressure = next(person["needs"]["hunger"] for person in partitioned["people"]
                                    if person["id"] == "p-target")
        self.assertAlmostEqual(one_boundary["simulation_time"], 3_600)
        self.assertAlmostEqual(partitioned["simulation_time"], 3_600)
        self.assertLessEqual(abs(whole_hour_pressure - partitioned_pressure), 0.000000002)

    def test_reconstructed_fifo_resource_releases_capacity_at_completion(self):
        before = shared_resource_snapshot()
        before["activities"][1].update(
            wait_reason=ActivityWaitReasonName.MEAL_PREPARATION.value,
            resource_requested_at=0,
        )

        result = advance_to_next_boundary(before)

        self.assertEqual(result["simulation_time"], 10)
        activities = {activity["id"]: activity for activity in result["activities"]}
        self.assertEqual(activities[1]["status"], "complete")
        self.assertEqual(activities[2]["status"], "waiting_resource")
        self.assertEqual(activities[2]["wait_reason"], ActivityWaitReasonName.MEAL_PREPARATION.value)
        self.assertEqual(activities[2]["remaining_seconds"], 10)
        self.assertEqual(result["meal_requests"][-1]["activity_id"], "2")
        completion, = [event for event in result["events"]
                       if event["kind"] == ActivityEventName.COMPLETED.value]
        self.assertEqual(completion["activity_id"], 1)
        self.assertEqual(before["simulation_time"], 0)

    def test_reconstructed_travel_moves_through_each_persisted_route_leg(self):
        state = {
            "simulation_time": 100,
            "people": [{"id": "p1", "location_id": "room", "needs": {
                "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}}],
            "locations": [
                {"id": "room", "activities": ["rest"], "capacities": {}},
                {"id": "corridor", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 2}},
            ],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "watch_tv", "target_location_id": "lounge",
                "route": [{"to": "corridor", "seconds": 5}, {"to": "lounge", "seconds": 7}],
                "route_index": 0, "stage": "travel", "status": "running", "remaining_seconds": 5,
                "duration_seconds": 600, "created_sequence": 1}],
        }

        first = advance_to_next_boundary(state)
        second = advance_to_next_boundary(first)

        self.assertEqual(first["simulation_time"], 105)
        self.assertEqual(first["people"][0]["location_id"], "corridor")
        self.assertEqual(second["simulation_time"], 112)
        self.assertEqual(second["people"][0]["location_id"], "lounge")
        self.assertTrue(any(event["kind"] == "person_arrived" and event["location_id"] == "corridor"
                            for event in first["events"]))
        self.assertEqual(state["simulation_time"], 100)

    def test_split_route_leg_records_one_departure_and_projects_arrival(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "p1", "location_id": "room", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "p2", "location_id": "lobby", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "room", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 2}},
                {"id": "lobby", "activities": ["watch_tv"], "capacities": {"watch_tv": 2}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "p1", "activity_code": "watch_tv", "target_location_id": "lounge",
                 "route": [{"from": "room", "to": "lounge", "seconds": 10}], "route_index": 0,
                 "departure_recorded_route_index": None, "stage": "travel", "status": "running",
                 "remaining_seconds": 10, "duration_seconds": 600, "created_sequence": 1},
                {"id": 2, "person_id": "p2", "activity_code": "watch_tv", "target_location_id": "lobby",
                 "route": [], "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 5, "duration_seconds": 5, "created_sequence": 2},
            ],
        }

        first = advance_to_next_boundary(state)
        second = advance_to_next_boundary(first)
        departure_events = [event for result in (first, second) for event in result["events"]
                            if event["kind"] == "person_departed"]
        arrival_events = [event for result in (first, second) for event in result["events"]
                          if event["kind"] == "person_arrived"]

        self.assertEqual(first["simulation_time"], 5)
        self.assertEqual(second["simulation_time"], 10)
        self.assertEqual(len(departure_events), 1)
        self.assertEqual(len(arrival_events), 1)
        self.assertEqual(second["activities"][0]["departure_recorded_route_index"], 0)
        normalized = [SimpleNamespace(
            kind="person_state_initialized", person_id="p1", location=SimpleNamespace(code="room"),
            payload={"activity_state": "none"}, activity_pk=None,
        )]
        normalized.extend(SimpleNamespace(
            kind=event["kind"], person_id=event["person_id"],
            location=SimpleNamespace(code=event["location_id"]),
            payload={key: event[key] for key in ("from_location_code", "to_location_code")
                     if key in event},
            activity_pk=event["activity_id"],
        ) for event in (departure_events[0], arrival_events[0]))
        location, activity, error = reduce_person_state_events(normalized)
        self.assertIsNone(error)
        self.assertEqual(location, {"state": "at_location", "value": "lounge"})
        self.assertEqual(activity, {"state": "none", "value": None})

    def test_physical_candidate_capture_uses_event_time_and_excludes_in_transit_people(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "arriver", "location_id": "room", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "present", "location_id": "lounge", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "traveler", "location_id": "lounge", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "room", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 4}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "arriver", "activity_code": "watch_tv",
                 "target_location_id": "lounge", "route": [{"from": "room", "to": "lounge",
                 "seconds": 10}], "route_index": 0, "departure_recorded_route_index": None,
                 "stage": "travel", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 1},
                {"id": 2, "person_id": "traveler", "activity_code": "watch_tv",
                 "target_location_id": "room", "route": [{"from": "lounge", "to": "room",
                 "seconds": 10}], "route_index": 0, "departure_recorded_route_index": None,
                 "stage": "travel", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 2},
            ],
        }

        result = advance_to_next_boundary(state)

        arrival_index, arrival = next((index, event) for index, event in enumerate(result["events"])
                                       if event["kind"] == "person_arrived"
                                       and event["person_id"] == "arriver")
        recipient_entry, = [entry for entry in result.get(
            "_physical_exposure_recipients_by_event_index", [])
            if entry["event_index"] == arrival_index]
        self.assertEqual(arrival["location_id"], "lounge")
        self.assertEqual(recipient_entry["recipient_codes"], ["present"])

    def test_equal_time_arrivals_capture_prior_callback_only(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "first", "location_id": "room-a", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "second", "location_id": "room-b", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "room-a", "activities": [], "capacities": {}},
                {"id": "room-b", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 4}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "first", "activity_code": "watch_tv",
                 "target_location_id": "lounge", "route": [{"from": "room-a", "to": "lounge",
                 "seconds": 10}], "route_index": 0, "departure_recorded_route_index": None,
                 "stage": "travel", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 1},
                {"id": 2, "person_id": "second", "activity_code": "watch_tv",
                 "target_location_id": "lounge", "route": [{"from": "room-b", "to": "lounge",
                 "seconds": 10}], "route_index": 0, "departure_recorded_route_index": None,
                 "stage": "travel", "status": "running", "remaining_seconds": 10,
                 "duration_seconds": 600, "created_sequence": 2},
            ],
        }

        result = advance_to_next_boundary(state)
        arrivals = [(index, event) for index, event in enumerate(result["events"])
                    if event["kind"] == "person_arrived"]
        captured = {entry["event_index"]: entry["recipient_codes"] for entry in result.get(
            "_physical_exposure_recipients_by_event_index", [])}

        self.assertEqual([event["person_id"] for _, event in arrivals], ["first", "second"])
        self.assertEqual(captured[arrivals[0][0]], [])
        self.assertEqual(captured[arrivals[1][0]], ["first"])

    def test_same_time_events_keep_simpy_queue_order(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": "p-arriving", "location_id": "room", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
                {"id": "p-finishing", "location_id": "restaurant", "needs": {
                    "hunger": 0.1, "thirst": 0.1, "fatigue": 0.1, "recreation": 0.1}},
            ],
            "locations": [
                {"id": "room", "activities": [], "capacities": {}},
                {"id": "lounge", "activities": ["watch_tv"], "capacities": {"watch_tv": 1}},
                {"id": "restaurant", "activities": ["eat"], "capacities": {"eat": 1}},
            ],
            "connections": [],
            "activities": [
                {"id": 1, "person_id": "p-arriving", "activity_code": "watch_tv", "target_location_id": "lounge",
                 "route": [{"to": "lounge", "seconds": 10}], "route_index": 0, "stage": "travel",
                 "status": "running", "remaining_seconds": 10, "duration_seconds": 15, "created_sequence": 1},
                {"id": 2, "person_id": "p-finishing", "activity_code": "eat", "target_location_id": "restaurant",
                 "route": [], "route_index": 0, "stage": "service", "status": "running",
                 "remaining_seconds": 10, "duration_seconds": 10, "created_sequence": 2,
                 "service_window_code": "dinner", "wait_reason": ""},
            ],
            "meal_requests": [{"activity_id": 2, "status": "ready", "service_window": "dinner",
                               "service_location_code": "restaurant"}],
        }

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual([event["kind"] for event in result["events"]],
                         ["person_departed", "person_arrived",
                          ActivityEventName.STATE_CHANGED.value, "activity_completed"])

    def test_same_time_ordering_preserves_actor_and_destination_contracts_without_false_cycle(self):
        events = [
            {"kind": PersonHistoryEventName.ARRIVED.value, "person_id": "guest-b",
             "location_id": "hall"},
            {"kind": "actor_mark", "person_id": "guest-b", "marker": "after-arrival"},
            {"kind": "actor_mark", "person_id": "guest-a", "marker": "before-arrival"},
            {"kind": PersonHistoryEventName.ARRIVED.value, "person_id": "guest-a",
             "location_id": "hall"},
        ]

        ordered = [events[index] for index in
                   _stable_same_time_event_order(events, [[3, 0]])]

        positions = {(event.get("person_id"), event.get("marker", event["kind"])): index
                     for index, event in enumerate(ordered)}
        self.assertLess(positions[("guest-a", "before-arrival")],
                        positions[("guest-a", PersonHistoryEventName.ARRIVED.value)])
        self.assertLess(positions[("guest-b", PersonHistoryEventName.ARRIVED.value)],
                        positions[("guest-b", "after-arrival")])
        arrivals = [event["person_id"] for event in ordered
                    if event["kind"] == PersonHistoryEventName.ARRIVED.value]
        self.assertEqual(arrivals, ["guest-a", "guest-b"])

    def test_all_people_reaching_the_same_pressure_threshold_are_recorded(self):
        state = {
            "simulation_time": 0,
            "people": [
                {"id": person_id, "location_id": "lobby", "needs": {
                    "hunger": 0.299, "thirst": 0.8, "fatigue": 0.8, "recreation": 0.8}}
                for person_id in ("p1", "p2")
            ],
            "locations": [{"id": "lobby", "activities": [], "capacities": {}}],
            "connections": [],
            "activities": [],
        }

        result = advance_to_next_boundary(state)

        thresholds = [event for event in result["events"]
                      if event["kind"] == "pressure_threshold_reached"]
        self.assertEqual(result["simulation_time"], 66)
        self.assertEqual([(event["person_id"], event["pressure"]) for event in thresholds],
                         [("p1", "hunger"), ("p2", "hunger")])

class HousekeepingDemandBoundaryTests(SimpleTestCase):
    def test_daily_0600_generation_event_is_a_reachable_engine_boundary(self):
        result = advance_to_next_boundary({
            "simulation_time": 18 * 3_600,
            "people": [], "locations": [], "connections": [],
            "activities": [], "staff_tasks": [],
        })
        self.assertEqual(result["simulation_time"], 24 * 3_600 + 6 * 3_600)
        self.assertIn(HousekeepingDemandEventName.GENERATION_DUE.value,
                      {event["kind"] for event in result["events"]})


class EngineRuntimeStreamFailureTests(SimpleTestCase):
    @staticmethod
    def _callback_failure_snapshot():
        return {
            "simulation_time": 0,
            "people": [{"id": "p1", "location_id": "room", "intention": "recreation",
                        "needs": {"hunger": 0.0, "thirst": 0.0, "fatigue": 0.0,
                                  "recreation": 0.55}}],
            "locations": [{"id": "room", "activities": ["read"], "capacities": {"read": 1}}],
            "connections": [],
            "activities": [{"id": 1, "person_id": "p1", "activity_code": "read",
                            "target_location_id": "room", "route": [], "route_index": 0,
                            "stage": "service", "status": "running", "remaining_seconds": 1_200,
                            "duration_seconds": 1_200, "created_sequence": 1}],
        }

    class _StreamWithFailingClose:
        def __init__(self, stream):
            self.stream = stream
            self.close_attempts = 0

        def __next__(self):
            return next(self.stream)

        def close(self):
            self.close_attempts += 1
            raise RuntimeError("injected stream cleanup failure")

    def test_callback_failure_after_simpy_progress_closes_the_retained_runtime(self):
        callback_calls = []

        def fail_completion(*_args):
            callback_calls.append(True)
            raise RuntimeError("injected intention completion failure")

        snapshot = self._callback_failure_snapshot()
        runtime = EngineRuntime(snapshot, intention_completion_handler=fail_completion)
        with self.assertRaisesRegex(RuntimeError, "injected intention completion failure"):
            for _ in range(8):
                runtime.advance_one_boundary()

        self.assertEqual(callback_calls, [True])
        self.assertGreater(runtime.environment.now, snapshot["simulation_time"])
        self.assertTrue(runtime.closed)
        failed_at = runtime.environment.now
        with self.assertRaisesRegex(RuntimeError, "Run runtime is closed"):
            runtime.advance_one_boundary()
        self.assertEqual(runtime.environment.now, failed_at)
        self.assertEqual(callback_calls, [True])

    def test_cleanup_failure_preserves_original_advance_error_and_releases_lock(self):
        callback_calls = []

        def fail_completion(*_args):
            callback_calls.append(True)
            raise RuntimeError("injected intention completion failure")

        runtime = EngineRuntime(
            self._callback_failure_snapshot(), intention_completion_handler=fail_completion,
        )
        failing_stream = self._StreamWithFailingClose(runtime._stream)
        runtime._stream = failing_stream

        with self.assertRaisesRegex(RuntimeError, "injected intention completion failure"):
            for _ in range(8):
                runtime.advance_one_boundary()

        self.assertEqual(callback_calls, [True])
        self.assertEqual(failing_stream.close_attempts, 1)
        self.assertGreater(runtime.environment.now, 0)
        self.assertTrue(runtime.closed)
        failed_at = runtime.environment.now
        with self.assertRaisesRegex(RuntimeError, "Run runtime is closed"):
            runtime.advance_one_boundary()
        self.assertEqual(runtime.environment.now, failed_at)
        self.assertEqual(callback_calls, [True])
        self.assertTrue(runtime._advance_lock.acquire(blocking=False))
        runtime._advance_lock.release()
