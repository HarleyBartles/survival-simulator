from copy import deepcopy
import json
from unittest import TestCase

from django.db.models import Max
from django.test import TestCase as DjangoTestCase

from world.codex import (ActivityEventName, ActivityFailureReason,
                         PersonHistoryEventName, RoomVisitEventName)
from world.engine import PHYSICAL_EXPOSURE_RECIPIENTS_KEY, advance_to_next_boundary
from world.models import Activity, Evidence, Person, StaffRoomAllocation, WorldEvent
from world.services import (OPEN_ACTIVITY_STATUSES, _snapshot, advance_run, create_run,
                            resolve_decisions)
from world.test_runtime_fixtures import (advance_run_with_owner,
                                         resolve_decisions_with_owner)


def _person(code, location, *, role="guest", party="party-a", personal_room=None,
            entry_kind=None):
    return {
        "id": code, "role": role, "party_code": party if role == "guest" else None,
        "personal_room_code": personal_room, "room_entry_activity_kind": entry_kind,
        "location_id": location, "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                             "recreation": 0, "danger": 0},
    }


def _activity(activity_id, person_id, route, *, created_sequence=1,
              kind="pursue_activity", staff_task_id=None, activity_code="sleep",
              target_location_id="bedroom"):
    return {
        "id": activity_id, "person_id": person_id, "kind": kind,
        "activity_code": activity_code, "staff_task_id": staff_task_id,
        "target_location_id": target_location_id, "route": route, "route_index": 0,
        "stage": "travel", "status": "running",
        "remaining_seconds": route[0]["seconds"] if route else 0,
        "duration_seconds": 30, "created_sequence": created_sequence,
    }


def _engine_snapshot(people, activities, *, occupant_capacity=2, staff_tasks=None):
    return {
        "simulation_time": 0,
        "people": people,
        "locations": [
            {"id": "lobby", "activities": ["watch_tv"], "capacities": {}},
            {"id": "hall", "activities": [], "capacities": {}},
            {"id": "bedroom", "activities": ["sleep"], "capacities": {},
             "party_code": "party-a", "occupant_capacity": occupant_capacity,
             "sleeping_capacity": 3},
        ],
        "connections": [], "activities": activities, "staff_tasks": staff_tasks or [],
    }


class BedroomOccupancyEngineTests(TestCase):
    def test_full_personal_room_rejects_entry_at_the_real_route_arrival(self):
        state = _engine_snapshot(
            [_person("guest-a", "bedroom"), _person("guest-b", "bedroom"),
             _person("guest-c", "lobby")],
            [_activity(1, "guest-c", [{"to": "bedroom", "seconds": 10}])],
        )

        result = advance_to_next_boundary(state)

        activity = result["activities"][0]
        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual(activity["status"], "failed")
        self.assertEqual(result["people"][2]["location_id"], "lobby")
        self.assertEqual([event["kind"] for event in result["events"]], [
            PersonHistoryEventName.DEPARTED.value,
            ActivityEventName.FAILED.value,
        ])
        failure = result["events"][1]
        self.assertEqual(failure["time"], 10)
        self.assertEqual(failure["person_id"], "guest-c")
        self.assertEqual(failure["activity_id"], 1)
        self.assertEqual(failure["activity_code"], "sleep")
        self.assertEqual(failure["location_id"], "bedroom")
        self.assertEqual(failure["reason_code"],
                         ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value)

    def test_personal_occupancy_does_not_override_room_assignment_permission(self):
        state = _engine_snapshot([_person("guest-c", "lobby")],
                                 [_activity(1, "guest-c", [{"to": "bedroom", "seconds": 10}])])
        state["locations"][-1]["party_code"] = "another-party"

        result = advance_to_next_boundary(state)

        self.assertEqual(result["people"][0]["location_id"], "lobby")
        failure = next(event for event in result["events"]
                       if event.get("kind") == ActivityEventName.FAILED.value)
        self.assertEqual(failure["reason_code"],
                         ActivityFailureReason.ROOM_ASSIGNMENT_CHANGED.value)
        self.assertNotEqual(failure["reason_code"],
                            ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value)

    def test_same_time_arrivals_use_stable_person_order_not_simpy_insertion_order(self):
        people = [_person("guest-current", "bedroom"),
                  _person("guest-z", "lobby"), _person("guest-a", "lobby")]
        # The one-segment guest-z timeout is scheduled before guest-a's final segment.
        # The explicit admission phase must still admit guest-a first by stable identity.
        activities = [
            _activity(1, "guest-z", [{"to": "bedroom", "seconds": 10}], created_sequence=1),
            _activity(2, "guest-a", [{"to": "hall", "seconds": 5},
                                     {"to": "bedroom", "seconds": 5}], created_sequence=2),
        ]

        outcomes = []
        for person_order, activity_order in ((people, activities),
                                             (list(reversed(people)), list(reversed(activities)))):
            result = _engine_snapshot(deepcopy(person_order), deepcopy(activity_order))
            events = []
            while result["simulation_time"] < 10:
                result = advance_to_next_boundary(result)
                events.extend(result["events"])
            admitted = [event["person_id"] for event in events
                        if event["kind"] == "person_arrived" and event["location_id"] == "bedroom"]
            rejected = [event["person_id"] for event in events
                        if event.get("reason_code") == ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value]
            outcomes.append((admitted, rejected))

        self.assertEqual(outcomes, [(["guest-a"], ["guest-z"]),
                                    (["guest-a"], ["guest-z"])])

    def test_persisted_in_transit_departure_frees_personal_slot_before_arrival(self):
        people = [_person("guest-stays", "bedroom"), _person("guest-leaves", "bedroom"),
                  _person("guest-arrives", "lobby")]
        leaving = _activity(1, "guest-leaves", [{"to": "lobby", "seconds": 10}],
                            activity_code="watch_tv", target_location_id="lobby")
        arriving = _activity(2, "guest-arrives", [{"to": "bedroom", "seconds": 10}],
                             created_sequence=2)
        result = advance_to_next_boundary(_engine_snapshot(people, [leaving, arriving]))

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual(result["activities"][1]["status"], "running")
        self.assertIn({"kind": "person_arrived", "time": 10,
                       "person_id": "guest-arrives", "location_id": "bedroom",
                       "activity_id": 2}, result["events"])

    def test_same_time_batch_closes_over_zero_duration_route_segments(self):
        state = _engine_snapshot(
            [_person("guest-current", "bedroom"), _person("guest-z", "lobby"),
             _person("guest-a", "lobby")],
            [_activity(1, "guest-z", [{"to": "bedroom", "seconds": 10}], created_sequence=1),
             _activity(2, "guest-a", [{"to": "hall", "seconds": 10},
                                      {"to": "bedroom", "seconds": 0}], created_sequence=2)],
        )
        events = []
        while state["simulation_time"] < 10:
            state = advance_to_next_boundary(state)
            events.extend(state["events"])

        self.assertIn(("guest-a", "bedroom"), [
            (event.get("person_id"), event.get("location_id"))
            for event in events if event["kind"] == "person_arrived"
        ])
        self.assertEqual([event["person_id"] for event in events
                          if event.get("reason_code")
                          == ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value], ["guest-z"])

    def test_reciprocal_routes_with_positive_next_legs_do_not_wait_on_final_targets(self):
        state = _engine_snapshot(
            [_person("guest-a", "lobby"), _person("guest-b", "hall")],
            [_activity(1, "guest-a", [{"to": "hall", "seconds": 10},
                                       {"to": "lobby", "seconds": 5}],
                       target_location_id="lobby"),
             _activity(2, "guest-b", [{"to": "lobby", "seconds": 10},
                                       {"to": "hall", "seconds": 5}],
                       created_sequence=2, target_location_id="hall")],
        )

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual({person["id"]: person["location_id"] for person in result["people"]},
                         {"guest-a": "hall", "guest-b": "lobby"})
        activities_by_id = {activity["id"]: activity for activity in result["activities"]}
        self.assertEqual({activity_id: (activity["route_index"], activity["remaining_seconds"])
                          for activity_id, activity in activities_by_id.items()},
                         {1: (1, 5), 2: (1, 5)})
        arrivals = [event for event in result["events"]
                    if event.get("kind") == PersonHistoryEventName.ARRIVED.value]
        self.assertEqual(len(arrivals), 2)
        self.assertEqual({(event["person_id"], event["location_id"]) for event in arrivals},
                         {("guest-a", "hall"), ("guest-b", "lobby")})

    def test_negative_route_index_is_rejected_before_a_traveler_is_scheduled(self):
        for invalid_index in (-1, 1.0, True):
            with self.subTest(route_index=invalid_index):
                activity = _activity(1, "guest-a", [{"to": "hall", "seconds": 10}])
                activity["route_index"] = invalid_index
                state = _engine_snapshot([_person("guest-a", "lobby")], [activity])

                with self.assertRaisesRegex(ValueError, "route_index must be between 0 and 1"):
                    advance_to_next_boundary(state)

    def test_mixed_zero_duration_routes_progress_without_cross_destination_wait(self):
        activities = [
            _activity(1, "guest-a", [{"to": "hall", "seconds": 10},
                                     {"to": "bedroom", "seconds": 0}],
                      created_sequence=2, kind="personal_activity",
                      target_location_id="bedroom"),
            _activity(2, "guest-b", [{"to": "bedroom", "seconds": 10},
                                     {"to": "hall", "seconds": 0}],
                      created_sequence=1, kind="personal_activity",
                      target_location_id="hall"),
        ]
        state = _engine_snapshot([_person("guest-a", "lobby"),
                                  _person("guest-b", "lobby")], activities,
                                 occupant_capacity=1)

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual({person["id"]: person["location_id"] for person in result["people"]},
                         {"guest-a": "bedroom", "guest-b": "hall"})
        activities_by_id = {activity["id"]: activity for activity in result["activities"]}
        self.assertEqual(activities_by_id[1]["status"], "running")
        self.assertEqual(activities_by_id[2]["status"], "failed")
        self.assertFalse(any(event.get("reason_code") ==
                             ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value
                             for event in result["events"]))
        arrivals = [event for event in result["events"]
                    if event.get("kind") == PersonHistoryEventName.ARRIVED.value]
        self.assertCountEqual(
            [(event["person_id"], event["location_id"]) for event in arrivals],
            [("guest-a", "hall"), ("guest-a", "bedroom"), ("guest-b", "bedroom"),
             ("guest-b", "hall")],
        )

    def test_mixed_cycle_keeps_bedroom_and_destination_exposure_orders(self):
        activities = [
            _activity(1, "guest-a", [{"to": "hall", "seconds": 10},
                                     {"to": "bedroom", "seconds": 0}],
                      created_sequence=2, kind="personal_activity",
                      target_location_id="bedroom"),
            _activity(2, "guest-b", [{"to": "bedroom", "seconds": 10},
                                     {"to": "hall", "seconds": 0}],
                      created_sequence=1, kind="personal_activity",
                      target_location_id="hall"),
        ]
        people = [_person("guest-a", "lobby"), _person("guest-b", "lobby"),
                  _person("hall-observer", "hall")]
        state = _engine_snapshot(people, activities, occupant_capacity=2)

        result = advance_to_next_boundary(state)

        self.assertEqual(result["simulation_time"], 10)
        self.assertEqual({person["id"]: person["location_id"] for person in result["people"]},
                         {"guest-a": "bedroom", "guest-b": "hall",
                          "hall-observer": "hall"})
        arrivals_by_person_and_location = {}
        for event_index, event in enumerate(result["events"]):
            if event.get("kind") != PersonHistoryEventName.ARRIVED.value:
                continue
            exposure, = [item for item in result.get(PHYSICAL_EXPOSURE_RECIPIENTS_KEY, [])
                         if item["event_index"] == event_index]
            arrivals_by_person_and_location[(event["person_id"], event["location_id"])] = (
                exposure["recipient_codes"]
            )

        self.assertEqual(arrivals_by_person_and_location[("guest-b", "hall")],
                         ["hall-observer"])
        self.assertEqual(arrivals_by_person_and_location[("guest-a", "hall")],
                         ["guest-b", "hall-observer"])

    def test_staff_room_visit_reaches_full_bedroom_without_using_personal_slot(self):
        people = [_person("guest-a", "bedroom"), _person("guest-b", "bedroom"),
                  _person("housekeeper", "lobby", role="staff", party=None)]
        task = {"id": "clean-room", "template_code": "guest_room_cleaning",
                "status": "claimed", "target_location_id": "bedroom", "available_at": 0,
                "expires_at": 1000, "owner_person_id": "housekeeper", "responses": []}
        activity = _activity(3, "housekeeper", [{"to": "bedroom", "seconds": 10}],
                             kind="staff_task", staff_task_id="clean-room",
                             activity_code="guest_room_cleaning")

        result = advance_to_next_boundary(_engine_snapshot(people, [activity], staff_tasks=[task]))

        self.assertEqual(result["activities"][0]["status"], "waiting_access")
        self.assertIn(RoomVisitEventName.ARRIVED.value,
                      [event["kind"] for event in result["events"]])
        self.assertNotIn(ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value,
                         [event.get("reason_code") for event in result["events"]])


class BedroomOccupancySnapshotTests(DjangoTestCase):
    def test_capacity_failure_persists_only_as_entrant_owned_source_linked_evidence(self):
        run = create_run(person_count=20, seed=2026121302, provider="scripted")
        resolve_decisions_with_owner(run)
        # Isolate the capacity failure from follow-on choices for other owners.
        run.people.update(intention="")
        guests = list(run.people.filter(role="guest").order_by("code")[:3])
        occupant_a, occupant_b, entrant = guests
        room = run.locations.filter(sleeping_capacity__isnull=False).order_by("code").first()
        lobby = run.locations.get(code="lobby")
        room.occupant_capacity = 2
        room.party_code = "capacity-test-party"
        room.save(update_fields=["occupant_capacity", "party_code"])
        Person.objects.filter(pk__in=[person.pk for person in guests]).update(
            party_code="capacity-test-party",
        )
        Person.objects.filter(pk__in=[occupant_a.pk, occupant_b.pk]).update(location=room)
        entrant.location = lobby
        entrant.hunger = entrant.thirst = entrant.fatigue = entrant.recreation = 0
        entrant.perceived_danger = 0
        entrant.save(update_fields=["location", "hunger", "thirst", "fatigue", "recreation",
                                    "perceived_danger"])
        Person.objects.exclude(pk__in=[person.pk for person in guests]).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        Activity.objects.filter(run=run, status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )
        activity = Activity.objects.create(
            run=run, person=entrant, kind="pursue_activity", activity_code="sleep",
            status=Activity.Status.RUNNING, origin=lobby, target=room,
            route=[{"to": room.code, "seconds": 1}], route_index=0, stage="travel",
            created_sequence=(run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1,
            started_at=run.simulation_time, due_at=run.simulation_time + 1,
            duration_seconds=30, remaining_seconds=1, open_token=entrant.code,
        )

        advance_run_with_owner(run)

        activity.refresh_from_db()
        failure = WorldEvent.objects.get(run=run, kind=ActivityEventName.FAILED.value,
                                        payload__activity_id=activity.pk)
        evidence = list(Evidence.objects.filter(run=run, event=failure))
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0].owner_id, entrant.pk)
        self.assertEqual(evidence[0].value["reason_code"],
                         ActivityFailureReason.BEDROOM_OCCUPANCY_FULL.value)
        evidence_value = json.dumps(evidence[0].value)
        self.assertNotIn(occupant_a.code, evidence_value)
        self.assertNotIn(occupant_b.code, evidence_value)
        self.assertNotIn("occupant_count", evidence_value)
        self.assertNotIn("occupant_codes", evidence_value)
        self.assertNotIn("occupant_count", failure.payload)
        self.assertNotIn("occupant_codes", failure.payload)
        owner_packet = run.boundaries.order_by("-sequence").first().decisions.get(
            person=entrant,
        ).packet
        self.assertNotIn(occupant_a.code, json.dumps(owner_packet))
        self.assertNotIn(occupant_b.code, json.dumps(owner_packet))
        self.assertNotIn("occupant_count", json.dumps(owner_packet))

    def test_terminal_staff_work_arrival_is_reconstructed_as_nonpersonal_occupancy(self):
        run = create_run(person_count=12, seed=2026121301, provider="scripted")
        staff = run.people.get(code="staff-cook-3")
        room = next(location for location in run.locations.filter(
            sleeping_capacity__isnull=False,
        ).order_by("code") if "staff" in location.access_roles)
        causal_event = WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="staff_room_accepted", actors=[staff.code],
            location=staff.location, payload={"room_code": room.code, "outcome": "allocated"},
        )
        StaffRoomAllocation.objects.create(
            run=run, person=staff, room=room, allocated_at=run.simulation_time,
            causal_event=causal_event,
        )
        staff.location = room
        staff.save(update_fields=["location"])
        activity = Activity.objects.create(
            run=run, person=staff, kind="staff_task", activity_code="guest_room_cleaning",
            status=Activity.Status.COMPLETE, origin=room, target=room, route=[], route_index=0,
            stage="service", created_sequence=9000, started_at=run.simulation_time,
            due_at=run.simulation_time, duration_seconds=1, remaining_seconds=0,
        )
        WorldEvent.objects.create(
            run=run, sequence=run.events.aggregate(value=Max("sequence"))["value"] + 1,
            simulation_time=run.simulation_time, kind="person_arrived", actors=[staff.code],
            location=room, payload={"activity_id": str(activity.pk)},
        )
        Activity.objects.filter(run=run, status__in=OPEN_ACTIVITY_STATUSES).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )

        snapshot = _snapshot(run)
        bedroom = next(item for item in snapshot["locations"] if item["id"] == room.code)

        bedroom["occupant_capacity"] = 1
        entrant_code = "staff-capacity-entrant"
        snapshot["people"].append({
            "id": entrant_code, "role": Person.Role.STAFF, "job_code": None,
            "party_code": None, "personal_room_code": room.code,
            "room_entry_activity_kind": None, "staff_schedule_code": None,
            "supervisor_id": None, "location_id": "lobby", "intention": None,
            "traits": {}, "needs": {"hunger": 0, "thirst": 0, "fatigue": 0,
                                     "recreation": 0, "danger": 0},
            "pressure_deferrals": {},
        })
        entrant_activity = _activity(
            "entrant-activity", entrant_code, [{"to": room.code, "seconds": 1}],
            target_location_id=room.code,
        )
        snapshot["activities"].append(entrant_activity)
        arrival_time = snapshot["simulation_time"] + 1

        result = advance_to_next_boundary(snapshot)

        self.assertEqual(result["people"][-1]["location_id"], room.code)
        self.assertIn({"kind": "person_arrived", "time": arrival_time, "person_id": entrant_code,
                       "location_id": room.code, "activity_id": "entrant-activity"},
                      result["events"])
