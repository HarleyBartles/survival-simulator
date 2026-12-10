from unittest.mock import patch

from django.test import TestCase

from world.codex import ActivityFailureReason
from world.models import Activity, Boundary, Connection, Person, WorldEvent
from world.services import _snapshot, advance_run, create_run, freeze_decisions, resolve_decisions
from world.scenario import create_storm_hotel_run


class BoundaryRecoveryTests(TestCase):
    def test_interrupted_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=6, seed=20261214, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        run.refresh_from_db()
        snapshot = _snapshot(run)
        activity_state = snapshot["activities"][0]
        activity = Activity.objects.get(pk=activity_state["id"])
        person = activity.person
        prior_decision_id = activity.causal_decision_id
        snapshot["simulation_time"] += 5
        activity_state["status"] = Activity.Status.INTERRUPTED
        activity_state["remaining_seconds"] = 10
        snapshot["events"] = [{
            "kind": "activity_interrupted", "time": snapshot["simulation_time"],
            "person_id": person.code, "activity_id": activity.id, "reason": "urgent_need",
        }]

        with patch("world.services.advance_to_next_boundary", return_value=snapshot):
            advance_run(run)

        activity.refresh_from_db()
        event = WorldEvent.objects.get(run=run, kind="activity_interrupted")
        boundary = Boundary.objects.order_by("-sequence").first()
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(activity.remaining_seconds, 10)
        self.assertIsNone(activity.open_token)
        self.assertEqual(event.causal_decision_id, prior_decision_id)
        self.assertEqual(list(boundary.decisions.values_list("person_id", flat=True)), [person.id])

    def test_failed_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=6, seed=20261213, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        person = run.people.get(code="guest-001")
        Activity.objects.filter(run=run).update(status=Activity.Status.CANCELLED, open_token=None)
        prior_decision = person.decisions.order_by("id").first()
        target = run.locations.get(code="restaurant")
        target.activities = [code for code in target.activities if code != "eat"]
        target.save(update_fields=["activities"])
        person.location = target
        person.hunger = 0.8
        person.save(update_fields=["location", "hunger"])
        activity = Activity.objects.create(
            run=run, person=person, kind="pursue_activity", activity_code="eat",
            status=Activity.Status.RUNNING, origin=person.location, target=target, route=[],
            route_index=0, stage="service", created_sequence=999,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=person.code,
            causal_decision=prior_decision,
        )
        run.refresh_from_db()
        other_request_counts = {
            other_person.id: other_person.decisions.count()
            for other_person in run.people.exclude(pk=person.pk)
        }
        before = {
            "time": run.simulation_time,
            "revision": run.revision,
            "event_count": run.events.count(),
            "boundary_count": Boundary.objects.filter(run=run).count(),
        }

        with patch("world.services.freeze_decisions", side_effect=RuntimeError("freeze failed")):
            with self.assertRaisesRegex(RuntimeError, "freeze failed"):
                advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, before["time"])
        self.assertEqual(run.revision, before["revision"])
        self.assertEqual(run.events.count(), before["event_count"])
        self.assertEqual(Boundary.objects.filter(run=run).count(), before["boundary_count"])
        self.assertEqual(activity.status, Activity.Status.RUNNING)

        result = advance_run(run)

        activity.refresh_from_db()
        failure = WorldEvent.objects.get(run=run, kind="activity_failed")
        self.assertEqual(result["simulation_time"], run.simulation_time)
        self.assertEqual(activity.status, Activity.Status.FAILED)
        self.assertEqual(failure.payload["activity_id"], activity.id)
        self.assertEqual(failure.payload["reason_code"], ActivityFailureReason.OFFERING_UNAVAILABLE.value)
        self.assertEqual(failure.location.code, target.code)
        self.assertEqual(failure.causal_decision_id, prior_decision.id)
        boundary = Boundary.objects.order_by("-sequence").first()
        self.assertEqual(list(boundary.decisions.values_list("person_id", flat=True)), [person.id])
        packet = boundary.decisions.get(person=person).packet
        self.assertNotIn("restaurant", {
            option["target_location_id"] for option in packet["options"]
        })
        for person_id, count in other_request_counts.items():
            self.assertEqual(run.people.get(pk=person_id).decisions.count(), count)

    def test_completed_intention_outcome_keeps_its_decision_causal_link(self):
        run = create_run(person_count=6, seed=20261212, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        person = run.people.get(code="guest-001")
        room = run.locations.get(party_code=person.party_code)
        person.location = room
        person.recreation = 0.55
        person.intention = "recreation"
        person.save(update_fields=["location", "recreation", "intention"])
        activity = person.activities.order_by("created_sequence").first()
        activity.activity_code = "read"
        activity.status = Activity.Status.RUNNING
        activity.origin = room
        activity.target = room
        activity.route = []
        activity.route_index = 0
        activity.stage = "service"
        activity.duration_seconds = 1_200
        activity.remaining_seconds = 1_200
        activity.due_at = run.simulation_time + 1_200
        activity.save(update_fields=["activity_code", "status", "origin", "target", "route",
                                     "route_index", "stage", "duration_seconds", "remaining_seconds", "due_at"])
        run.activities.exclude(pk=activity.pk).update(status=Activity.Status.CANCELLED, open_token=None)

        advance_run(run)

        person.refresh_from_db()
        activity.refresh_from_db()
        completion = WorldEvent.objects.get(run=run, kind="intention_completed")
        self.assertIsNone(person.intention or None)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(completion.payload["intention"], "recreation")
        self.assertEqual(completion.causal_decision_id, activity.causal_decision_id)

    def test_unreachable_known_lounge_does_not_enter_frozen_options(self):
        run = create_storm_hotel_run(person_count=6, seed=20261211, provider="scripted")
        person = run.people.get(code="guest-001")
        person.recreation = 0.8
        person.save(update_fields=["recreation"])
        Connection.objects.filter(run=run, origin__code="corridor-f0", destination__code="stairs-f0").delete()
        Connection.objects.filter(run=run, origin__code="stairs-f0", destination__code="corridor-f0").delete()

        boundary = freeze_decisions(run, person_codes=[person.code])

        request = boundary.decisions.get(person=person)
        offered_targets = {option["target_location_id"] for option in request.packet["options"]}
        self.assertIn(None, offered_targets)
        self.assertIn("read", {option["activity_code"] for option in request.packet["options"]})
        self.assertNotIn("lounge", offered_targets)

    def test_boundary_persists_the_selected_intention_code_from_engine_state(self):
        run = create_run(person_count=6, seed=20261210, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        person = run.people.order_by("id").first()
        person.intention = "recreation"
        person.save(update_fields=["intention"])
        snapshot = _snapshot(run)
        snapshot["simulation_time"] += 30
        snapshot["people"][0]["intention"] = None
        snapshot["events"] = [{"kind": "intention_completed", "time": snapshot["simulation_time"],
                               "person_id": person.code, "intention": "recreation",
                               "pressure": "recreation", "pressure_value": 0.2,
                               "threshold": 0.45}]

        with patch("world.services.advance_to_next_boundary", return_value=snapshot):
            advance_run(run)

        person.refresh_from_db()
        event = WorldEvent.objects.get(run=run, kind="intention_completed")
        self.assertEqual(person.intention, "")
        self.assertEqual(event.payload["intention"], "recreation")

    def test_run_is_marked_complete_when_no_future_work_remains(self):
        run = create_run(person_count=6, seed=20261209, provider="scripted")
        resolve_decisions(run, provider_name="scripted")

        with patch("world.services.advance_to_next_boundary", return_value={"no_future_work": True}):
            result = advance_run(run)

        run.refresh_from_db()
        self.assertTrue(result["no_future_work"])
        self.assertEqual(run.status, run.Status.COMPLETE)

    def test_same_time_pressure_events_freeze_one_decision_per_eligible_person(self):
        run = create_run(person_count=6, seed=20261209, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        due_people = list(Person.objects.filter(run=run, role=Person.Role.GUEST).order_by("id")[:2])
        due_codes = [person.code for person in due_people]

        def reach_thresholds_together(snapshot):
            snapshot["simulation_time"] += 66
            for person in snapshot["people"]:
                if person["id"] in due_codes:
                    person["needs"]["hunger"] = 0.8
            for activity in snapshot["activities"]:
                activity["status"] = Activity.Status.COMPLETE
                activity["remaining_seconds"] = 0
            snapshot["events"] = [{
                "kind": "pressure_threshold_reached",
                "time": snapshot["simulation_time"],
                "person_id": code,
                "pressure": "hunger",
            } for code in due_codes]
            return snapshot

        with patch("world.services.advance_to_next_boundary", side_effect=reach_thresholds_together):
            result = advance_run(run)

        boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        decisions = list(boundary.decisions.select_related("person").order_by("person__code"))
        self.assertEqual(result["simulation_time"], 18 * 60 * 60 + 66)
        self.assertEqual({decision.person.code for decision in decisions}, set(due_codes))
        self.assertEqual({decision.boundary.simulation_time for decision in decisions},
                         {result["simulation_time"]})

    def test_state_and_events_roll_back_when_decision_freezing_fails(self):
        run = create_run(person_count=6, seed=20261209, provider="scripted")
        resolve_decisions(run, provider_name="scripted")
        run.refresh_from_db()
        before = {
            "simulation_time": run.simulation_time,
            "revision": run.revision,
            "event_count": WorldEvent.objects.filter(run=run).count(),
            "running_activity_count": Activity.objects.filter(run=run, status=Activity.Status.RUNNING).count(),
        }

        def complete_boundary(snapshot):
            snapshot["simulation_time"] += 1
            first = snapshot["activities"][0]
            for activity in snapshot["activities"]:
                activity["status"] = Activity.Status.COMPLETE
                activity["remaining_seconds"] = 0
            snapshot["events"] = [{
                "kind": "activity_completed",
                "time": snapshot["simulation_time"],
                "person_id": first["person_id"],
                "activity_id": first["id"],
                "activity_code": first["activity_code"],
                "location_id": first["target_location_id"],
            }]
            return snapshot

        with patch("world.services.advance_to_next_boundary", side_effect=complete_boundary):
            with patch("world.services.freeze_decisions", side_effect=RuntimeError("simulated freeze failure")):
                with self.assertRaisesRegex(RuntimeError, "simulated freeze failure"):
                    advance_run(run)

        run.refresh_from_db()
        self.assertEqual(run.simulation_time, before["simulation_time"])
        self.assertEqual(run.revision, before["revision"])
        self.assertEqual(WorldEvent.objects.filter(run=run).count(), before["event_count"])
        self.assertEqual(
            Activity.objects.filter(run=run, status=Activity.Status.RUNNING).count(),
            before["running_activity_count"],
        )
