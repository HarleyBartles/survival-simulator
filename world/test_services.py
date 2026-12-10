from unittest.mock import patch

from django.test import TestCase

from world.models import Activity, Boundary, Person, WorldEvent
from world.services import advance_run, create_run, resolve_decisions


class BoundaryRecoveryTests(TestCase):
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
