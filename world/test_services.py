from unittest.mock import patch

from django.test import TestCase

from world.codex import (ActivityFailureReason, ActivityKindName, ActivityStageName, DecisionPacket,
                         StaffWorkActionName, StaffWorkName,
                         StaffWorkEventName, StaffWorkOption)
from world.decision import DecisionError
from world.models import Activity, Boundary, Connection, DecisionRequest, Person, StaffTask, WorldEvent
from world.services import (_apply_boundary, _snapshot, advance_run, create_run,
                             freeze_decisions, resolve_decisions, _validate_staff_task_scope)
from world.scenario import create_storm_hotel_run


class BoundaryRecoveryTests(TestCase):
    def test_interrupted_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=12, seed=20261214, provider="scripted")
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


class StaffWorkOpportunityTests(TestCase):
    def _answer_boundary(self, boundary, task_people=()):
        task_people = set(task_people)
        for request in boundary.decisions.select_related("person").order_by("person_id"):
            packet = DecisionPacket.model_validate(request.packet)
            task_option = next((option for option in packet.options
                                if isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT), None)
            if request.person.code in task_people:
                self.assertIsNotNone(task_option)
                selected = task_option
            else:
                selected = packet.options[0]
            request.answer = {"option_id": selected.id}
            request.status = DecisionRequest.Status.ANSWERED
            request.save(update_fields=["answer", "status"])

    def test_due_work_is_only_offered_to_eligible_cooks_and_has_a_stable_schedule(self):
        run = create_run(person_count=12, seed=20261217, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        initial_task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        future_tasks = list(run.staff_tasks.filter(status=StaffTask.Status.SCHEDULED).order_by("available_at"))

        self.assertEqual(run.staff_tasks.count(), 7)
        self.assertEqual(initial_task.available_at, run.simulation_time)
        self.assertTrue(future_tasks)
        packets = {request.person.code: DecisionPacket.model_validate(request.packet)
                   for request in boundary.decisions.select_related("person")}
        cook_packet = packets["staff-cook-1"]
        self.assertNotIn("staff-cook-2", cook_packet.model_dump_json())
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.ACCEPT
                            for option in cook_packet.options))
        for code, typed in packets.items():
            if code.startswith("staff-") and not code.startswith("staff-cook-"):
                self.assertFalse(any(isinstance(option, StaffWorkOption) for option in typed.options))

        replay = create_run(person_count=12, seed=20261217, provider="scripted")
        self.assertEqual(list(run.staff_tasks.values_list("code", "available_at", "expires_at")),
                         list(replay.staff_tasks.values_list("code", "available_at", "expires_at")))

    def test_staff_task_rejects_a_person_from_another_run(self):
        run = create_run(person_count=12, seed=20261220, provider="scripted")
        other_run = create_run(person_count=12, seed=20261221, provider="scripted")
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        person = other_run.people.get(code="staff-cook-1")

        with self.assertRaisesRegex(DecisionError, "must remain within one run and hotel"):
            _validate_staff_task_scope(run, person, task)

    def test_paused_owner_cannot_claim_another_task_even_from_a_stale_packet(self):
        run = create_storm_hotel_run(person_count=12, seed=20261226, provider="scripted")
        person = run.people.get(code="staff-cook-1")
        available = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        paused = StaffTask.objects.create(
            run=run, code="kitchen-preparation:paused-test", template_code=available.template_code,
            status=StaffTask.Status.PAUSED, target=available.target,
            available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
            owner=person,
        )
        boundary = freeze_decisions(run, person_codes=[person.code])
        request = boundary.decisions.get(person=person)
        packet = DecisionPacket.model_validate(request.packet)
        self.assertFalse(any(isinstance(option, StaffWorkOption)
                             and option.action == StaffWorkActionName.ACCEPT
                             for option in packet.options))
        self.assertTrue(any(isinstance(option, StaffWorkOption)
                            and option.action == StaffWorkActionName.RESUME
                            for option in packet.options))

        raw_packet = packet.model_dump(mode="json")
        stale_accept = StaffWorkOption(
            id=f"task:{available.code}:accept", kind="task", action=StaffWorkActionName.ACCEPT,
            task_id=available.code, task_code=StaffWorkName.KITCHEN_PREPARATION,
            task_status=StaffTask.Status.AVAILABLE, owner_person_id=None,
            reason="Stale frozen task choice", label="Accept the stale task", estimated_duration_seconds=1_800,
        )
        raw_packet["options"].append(stale_accept.model_dump(mode="json"))
        request.packet = raw_packet
        request.answer = {"option_id": stale_accept.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["packet", "answer", "status"])

        _apply_boundary(boundary.pk)

        available.refresh_from_db()
        paused.refresh_from_db()
        self.assertEqual(available.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(available.owner_id)
        self.assertEqual(paused.status, StaffTask.Status.PAUSED)
        self.assertEqual(paused.owner_id, person.pk)
        self.assertTrue(available.responses.filter(person=person).exists())
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value).count(), 1)

    def test_deferred_task_response_is_included_in_engine_state_with_its_cause(self):
        run = create_run(person_count=12, seed=20261222, provider="scripted")
        task = run.staff_tasks.get(status=StaffTask.Status.AVAILABLE)
        person = run.people.get(code="staff-cook-1")
        decision = person.decisions.first()
        response = task.responses.create(
            person=person, deferred_until=run.simulation_time + 3_600, causal_decision=decision,
        )

        task_state = next(item for item in _snapshot(run)["staff_tasks"] if item["id"] == task.code)

        self.assertEqual(task_state["responses"], [{
            "person_id": person.code, "deferred_until": response.deferred_until,
            "causal_decision_id": decision.pk,
        }])

    def test_paused_task_choice_resumes_the_same_activity_and_work_remaining(self):
        run = create_run(person_count=12, seed=20261223, provider="scripted")
        first_boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(first_boundary, {"staff-cook-1"})
        _apply_boundary(first_boundary.pk)
        task = run.staff_tasks.get(status=StaffTask.Status.CLAIMED)
        activity = task.activities.get(status=Activity.Status.RUNNING)
        activity.status = Activity.Status.INTERRUPTED
        activity.remaining_seconds = 1_200
        activity.interrupted_at = run.simulation_time + 600
        activity.open_token = None
        activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])

        boundary = freeze_decisions(run, person_codes=[task.owner.code])
        request = boundary.decisions.get(person=task.owner)
        packet = DecisionPacket.model_validate(request.packet)
        resume = next(option for option in packet.options
                      if isinstance(option, StaffWorkOption)
                      and option.action == StaffWorkActionName.RESUME)
        request.answer = {"option_id": resume.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner.code, "staff-cook-1")
        self.assertEqual(task.activities.count(), 1)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.remaining_seconds, 1_200)
        self.assertEqual(activity.open_token, "staff-cook-1")

    def test_releasing_paused_work_respects_personal_review_times_before_reoffering(self):
        run = create_storm_hotel_run(person_count=12, seed=20261225, provider="scripted")
        other_cooks = list(run.people.filter(code__in=["staff-cook-2", "staff-cook-3", "staff-cook-4"])
                           .select_related("location").order_by("code"))
        Activity.objects.bulk_create([
            Activity(run=run, person=person, kind=ActivityKindName.PERSONAL_ACTIVITY.value,
                     activity_code="read", status=Activity.Status.RUNNING,
                     origin=person.location, target=person.location, route=[], route_index=0,
                     stage=ActivityStageName.SERVICE.value, created_sequence=index,
                     started_at=run.simulation_time, due_at=run.simulation_time + 600,
                     duration_seconds=600, remaining_seconds=600, open_token=person.code)
            for index, person in enumerate(other_cooks, start=1)
        ])
        first_boundary = freeze_decisions(run, person_codes=["staff-cook-1"])
        self._answer_boundary(first_boundary, {"staff-cook-1"})
        _apply_boundary(first_boundary.pk)
        task = run.staff_tasks.get(status=StaffTask.Status.CLAIMED)
        owner = task.owner
        activity = task.activities.get(status=Activity.Status.RUNNING)
        activity.status = Activity.Status.INTERRUPTED
        activity.remaining_seconds = 1_200
        activity.interrupted_at = run.simulation_time + 600
        activity.open_token = None
        activity.save(update_fields=["status", "remaining_seconds", "interrupted_at", "open_token"])
        task.status = StaffTask.Status.PAUSED
        task.save(update_fields=["status"])
        Activity.objects.filter(run=run, person__in=other_cooks).update(
            status=Activity.Status.CANCELLED, open_token=None,
        )

        boundary = freeze_decisions(run, person_codes=[owner.code])
        request = boundary.decisions.get(person=owner)
        packet = DecisionPacket.model_validate(request.packet)
        release = next(option for option in packet.options
                       if isinstance(option, StaffWorkOption)
                       and option.action == StaffWorkActionName.RELEASE)
        prior_availability_sequence = task.causal_event.sequence
        request.answer = {"option_id": release.id}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.pk)

        task.refresh_from_db()
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        release_event = run.events.get(kind=StaffWorkEventName.RELEASED.value)
        self.assertEqual(task.causal_event_id, release_event.pk)
        self.assertEqual(release_event.causal_event_sequence, prior_availability_sequence)
        self.assertTrue(set(person.code for person in other_cooks).issubset(release_event.actors))
        self.assertEqual(task.responses.get(person=owner).deferred_until,
                         run.simulation_time + 3_600)
        reoffer = run.boundaries.order_by("-sequence").first()
        cook_packets = {item.person.code: DecisionPacket.model_validate(item.packet)
                        for item in reoffer.decisions.select_related("person")}
        if owner.code in cook_packets:
            self.assertFalse(any(isinstance(option, StaffWorkOption)
                                 and option.action == StaffWorkActionName.ACCEPT
                                 for option in cook_packets[owner.code].options))
        for cook in other_cooks:
            decision = reoffer.decisions.get(person=cook)
            self.assertIn(release_event.sequence, decision.causal_event_sequences)
            self.assertTrue(any(isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT
                                for option in cook_packets[cook.code].options))

    def test_simultaneous_acceptance_has_one_owner_and_reopens_the_losing_choice(self):
        run = create_run(person_count=12, seed=20261218, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(boundary, {"staff-cook-1", "staff-cook-2"})

        _apply_boundary(boundary.pk)

        task = StaffTask.objects.get(run=run, status=StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner.code, "staff-cook-1")
        self.assertEqual(task.activities.filter(status=Activity.Status.RUNNING).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.CLAIM_CONFLICT.value).count(), 1)
        conflict = run.events.get(kind=StaffWorkEventName.CLAIM_CONFLICT.value)
        self.assertEqual(conflict.actors, ["staff-cook-2"])

        latest = run.boundaries.order_by("-sequence").first()
        if latest.sequence > boundary.sequence:
            retry = latest.decisions.get(person__code="staff-cook-2")
            retry_packet = DecisionPacket.model_validate(retry.packet)
            self.assertFalse(any(isinstance(option, StaffWorkOption)
                                and option.action == StaffWorkActionName.ACCEPT
                                for option in retry_packet.options))

    def test_timed_kitchen_work_completes_once_and_records_its_decision_cause(self):
        run = create_run(person_count=12, seed=20261219, provider="scripted")
        boundary = run.boundaries.get(sequence=1)
        self._answer_boundary(boundary, {"staff-cook-1"})
        _apply_boundary(boundary.pk)

        task = StaffTask.objects.get(run=run, status=StaffTask.Status.CLAIMED)
        activity = task.activities.get(status=Activity.Status.RUNNING)
        Activity.objects.exclude(pk=activity.pk).update(status=Activity.Status.CANCELLED, open_token=None)
        Person.objects.filter(run=run).update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)

        advance_run(run)

        task.refresh_from_db()
        activity.refresh_from_db()
        completion = WorldEvent.objects.get(run=run, kind=StaffWorkEventName.COMPLETED.value)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(completion.actors, ["staff-cook-1"])
        self.assertEqual(completion.causal_decision_id, activity.causal_decision_id)
        self.assertEqual(completion.payload["task_id"], task.code)
        self.assertIn("does not create meal inventory", completion.payload["outcome"])
        self.assertEqual(WorldEvent.objects.filter(run=run, kind=StaffWorkEventName.COMPLETED.value).count(), 1)

    def test_failed_activity_is_persisted_and_reopens_only_its_owner_for_choice(self):
        run = create_run(person_count=12, seed=20261213, provider="scripted")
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
        run = create_run(person_count=12, seed=20261212, provider="scripted")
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
        activity.duration_seconds = 1
        activity.remaining_seconds = 1
        activity.due_at = run.simulation_time + 1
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
        run = create_storm_hotel_run(person_count=12, seed=20261211, provider="scripted")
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
        run = create_run(person_count=12, seed=20261210, provider="scripted")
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
        run = create_run(person_count=12, seed=20261209, provider="scripted")
        resolve_decisions(run, provider_name="scripted")

        with patch("world.services.advance_to_next_boundary", return_value={"no_future_work": True}):
            result = advance_run(run)

        run.refresh_from_db()
        self.assertTrue(result["no_future_work"])
        self.assertEqual(run.status, run.Status.COMPLETE)

    def test_same_time_pressure_events_freeze_one_decision_per_eligible_person(self):
        run = create_run(person_count=12, seed=20261209, provider="scripted")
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
        run = create_run(person_count=12, seed=20261209, provider="scripted")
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
