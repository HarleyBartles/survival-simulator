from django.db import IntegrityError
from django.db.models import Max
from django.test import TestCase
from unittest.mock import patch

from world.codex import (
    ActivityEventName, ActivityKindName, ActivityStageName, DecisionPacket,
    RoomVisitAccessActionName, RoomVisitAccessOption, RoomVisitEventName,
    RoomVisitResponseActionName, RoomVisitResponseOption, STAFF_WORK_DEFINITIONS,
    StaffWorkEventName, StaffWorkName, StaffWorkOption,
)
from world.decision import DecisionError
from world.knowledge import EvidenceKind, EvidencePredicate, RoomVisitExperienceOutcome
from world.models import (
    Activity, Boundary, DecisionRequest, Evidence, Person, RoomVisitRequest,
    RoomVisitResponse, Run, StaffTask, StaffTaskResponse, WorldEvent,
)
from world.scenario import create_storm_hotel_run
from world.scenario_contract import ROOM_VISIT_RESPONSE_WINDOW_SECONDS
from world.services import (
    _apply_boundary, _snapshot, advance_run, create_room_visit_request, create_run_runtime,
    serialize_person,
)
from world.test_staff_fixtures import (
    LegacyJointChoiceServiceTests, freeze_legacy_decisions,
)
from world.housekeeping.tests.fixtures import (
    HousekeepingTestFixtureMixin, _add_room_cleaning_fixture,
)


class HousekeepingRoomVisitLifecycleTests(
    HousekeepingTestFixtureMixin, LegacyJointChoiceServiceTests, TestCase,
):
    def _expired_room_visit(self, *, guest_remains_in_room, partial_response=False,
                            reconstruct_runtime=False):
        run = create_storm_hotel_run(person_count=20, seed=20261239, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2 if partial_response else 1])
        guest = guests[0]
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk__in=[item.pk for item in guests]).update(
            location=other_room,
        )
        Person.objects.filter(pk__in=[item.pk for item in guests]).update(location=task.target)
        # This fixture is about the housekeeping response deadline, not unrelated
        # need thresholds that can create earlier decision boundaries.
        Person.objects.filter(run=run).update(
            hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0,
        )
        # Keep one independent drive available so a later decision can prove
        # the housekeeper carries their new observation into a real packet.
        Person.objects.filter(pk=housekeeper.pk).update(recreation=0.8)
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        if partial_response:
            response = visit.responses.get(person=guest)
            response.status = RoomVisitResponse.Status.ALLOWED
            response.responded_at = run.simulation_time + 1
            response.save(update_fields=["status", "responded_at"])
        if not guest_remains_in_room:
            guest.location = other_room
            guest.save(update_fields=["location"])
        run.refresh_from_db()
        runtime = create_run_runtime(run) if reconstruct_runtime else None
        advance_run(run, runtime=runtime)
        run.refresh_from_db()
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        boundary = run.boundaries.order_by("-sequence").first()
        if boundary is None:
            return run, housekeeper, guest, task, activity, visit, None, None, None
        decision = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(decision.packet)
        return run, housekeeper, guest, task, activity, visit, boundary, decision, packet

    def test_reconstructed_runtime_expires_pending_room_visit_once(self):
        run, housekeeper, guest, task, activity, visit, boundary, _, _ = self._expired_room_visit(
            guest_remains_in_room=True, reconstruct_runtime=True,
        )
        self.assertIsNotNone(boundary, "reconstructed pending room visit must reach its deadline boundary")

        deadline, = run.events.filter(
            kind=RoomVisitEventName.DEADLINE_REACHED.value,
            payload__request_id=visit.code,
        )
        interrupted, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        )
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, visit.deadline_at)
        self.assertEqual(visit.status, RoomVisitRequest.Status.EXPIRED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        self.assertEqual(deadline.simulation_time, visit.deadline_at)
        self.assertEqual(interrupted.person_id, housekeeper.pk)
        self.assertEqual(interrupted.causal_event_sequence, deadline.sequence)
        self.assertEqual(run.events.filter(
            kind=RoomVisitEventName.DEADLINE_REACHED.value,
            payload__request_id=visit.code,
        ).count(), 1)
        self.assertEqual(run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        ).count(), 1)
        result = Evidence.objects.get(
            event=deadline, owner=housekeeper,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event=deadline, owner=guest,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())


    def test_expired_shared_room_packet_says_permission_was_not_granted_without_revealing_answers(self):
        _, housekeeper, guest, _, _, visit, _, _, packet = self._expired_room_visit(
            guest_remains_in_room=True, partial_response=False,
        )
        access_prompt = packet.room_visit_access[0]

        self.assertFalse(access_prompt.permission_granted)
        packet_json = packet.model_dump_json()
        self.assertNotIn(guest.code, packet_json)
        self.assertNotIn("no_response_received", packet_json)
        self.assertFalse(Evidence.objects.filter(
            owner=guest, predicate=EvidencePredicate.ROOM_VISIT_RESPONSE.value,
        ).exists())
        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.DEADLINE_REACHED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertIn(result.event.sequence,
                      {item.source_event_sequence for item in packet.known_evidence})


    def test_simpy_room_arrival_freezes_only_the_present_guests_before_cleaning(self):
        run = create_storm_hotel_run(person_count=20, seed=20261232, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.RUNNING,
            origin=housekeeper.location, target=task.target,
            route=[{"to": task.target.code, "seconds": 10}], route_index=0,
            stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 10,
            duration_seconds=600, remaining_seconds=10, open_token=housekeeper.code,
            staff_task=task,
        )
        result = _snapshot(run)
        result["simulation_time"] += 10
        next(person for person in result["people"] if person["id"] == housekeeper.code)["location_id"] = task.target.code
        activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.WAITING_ACCESS,
                               "stage": ActivityStageName.ACCESS_CHECK.value,
                               "remaining_seconds": activity.duration_seconds})
        result["events"] = [{
            "kind": RoomVisitEventName.ARRIVED.value, "time": result["simulation_time"],
            "person_id": housekeeper.code, "activity_id": activity.pk,
            "task_id": task.code, "location_id": task.target.code,
        }]

        with patch("world.services.advance_to_next_boundary", return_value=result):
            advance_run(run)

        run.refresh_from_db()
        visit = run.room_visit_requests.get()
        boundary = run.boundaries.get(sequence=1)
        self.assertEqual(visit.deadline_at, run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
        self.assertEqual(list(boundary.decisions.values_list("person__code", flat=True)), [guest.code])
        packet = DecisionPacket.model_validate(boundary.decisions.get().packet)
        self.assertEqual(packet.room_visit_requests[0].request_id, visit.code)
        self.assertEqual(visit.activity.status, Activity.Status.WAITING_ACCESS)
        self.assertEqual(visit.activity.remaining_seconds, visit.activity.duration_seconds)


    def test_advance_at_closing_time_records_and_releases_late_room_arrival(self):
        run = create_storm_hotel_run(person_count=20, seed=202612341, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        closing = 18 * 3_600
        run.simulation_time = closing - 10
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.RUNNING,
            origin=housekeeper.location, target=task.target,
            route=[{"to": task.target.code, "seconds": 10}], route_index=0,
            stage=ActivityStageName.TRAVEL.value, created_sequence=1,
            started_at=run.simulation_time, due_at=closing,
            duration_seconds=600, remaining_seconds=10, open_token=housekeeper.code,
            staff_task=task,
        )
        result = _snapshot(run)
        result["simulation_time"] = closing
        next(person for person in result["people"]
             if person["id"] == housekeeper.code)["location_id"] = task.target.code
        activity_state = next(item for item in result["activities"] if item["id"] == activity.pk)
        activity_state.update({"status": Activity.Status.WAITING_ACCESS,
                               "stage": ActivityStageName.ACCESS_CHECK.value,
                               "remaining_seconds": activity.duration_seconds})
        result["events"] = [{
            "kind": RoomVisitEventName.ARRIVED.value, "time": closing,
            "person_id": housekeeper.code, "activity_id": activity.pk,
            "task_id": task.code, "location_id": task.target.code,
        }]

        with patch("world.services.advance_to_next_boundary", return_value=result):
            advance_run(run)

        run.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        skipped_events = run.events.filter(kind=RoomVisitEventName.SKIPPED.value)
        self.assertTrue(skipped_events.exists(), list(run.events.order_by("-sequence")
                                                     .values_list("kind", flat=True)[:8]))
        skipped = skipped_events.get()
        self.assertEqual(run.simulation_time, closing)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(skipped.payload["reason"], "cleaning_window_closed")
        self.assertEqual(skipped.simulation_time, closing)
        cancelled, = run.events.filter(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancelled.causal_event_sequence, skipped.sequence)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).exists())
        self.assertFalse(RoomVisitRequest.objects.filter(run=run).exists())


    def test_final_room_consent_after_closing_is_preserved_without_cleaning_start(self):
        run = create_storm_hotel_run(person_count=20, seed=202612342, provider="scripted")
        self._rewind_fixture_run(run, 18 * 3_600 - 30)
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        self._rewind_fixture_run(run, 18 * 3_600 - 30)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code])
        decision = boundary.decisions.get(person=guest)
        packet = DecisionPacket.model_validate(decision.packet)
        allow = next(option for option in packet.options
                     if isinstance(option, RoomVisitResponseOption)
                     and option.action == RoomVisitResponseActionName.ALLOW)
        decision.answer = {"option_id": allow.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = 18 * 3_600 + 10
        run.save(update_fields=["simulation_time"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        response = visit.responses.get(person=guest)
        skipped_events = run.events.filter(kind=RoomVisitEventName.SKIPPED.value)
        self.assertTrue(skipped_events.exists(), list(run.events.order_by("-sequence")
                                                     .values_list("kind", flat=True)[:8]))
        skipped = skipped_events.get()
        self.assertEqual(response.status, RoomVisitResponse.Status.ALLOWED)
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(skipped.payload["reason"], "cleaning_window_closed")
        self.assertEqual(skipped.simulation_time, run.simulation_time)
        cancellations = run.events.filter(activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value)
        self.assertEqual(cancellations.count(), 1)
        self.assertEqual(cancellations.get().causal_event_sequence, skipped.sequence)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).exists())


    def test_empty_room_at_arrival_starts_timed_cleaning_without_a_visit_request(self):
        run = create_storm_hotel_run(person_count=20, seed=20261243, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).update(location=other_room)
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.order_by("-sequence").first().sequence + 1),
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )

        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )

        activity.refresh_from_db()
        self.assertIsNone(visit)
        self.assertFalse(RoomVisitRequest.objects.filter(activity=activity).exists())
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        self.assertEqual(activity.remaining_seconds, activity.duration_seconds)
        started = run.events.get(kind=RoomVisitEventName.CLEANING_STARTED.value)
        self.assertEqual(started.payload["outcome"], "room_empty_at_arrival")


    def test_no_answer_wakes_only_housekeeper_for_key_or_leave_and_releases_on_leave(self):
        run = create_storm_hotel_run(person_count=20, seed=20261233, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        run.refresh_from_db()
        advance_run(run)
        run.refresh_from_db()
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(run.simulation_time, visit.deadline_at)
        self.assertEqual(visit.status, RoomVisitRequest.Status.EXPIRED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(task.status, StaffTask.Status.PAUSED)
        self.assertEqual(activity.status, Activity.Status.INTERRUPTED)
        interrupted, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
        )
        self.assertEqual(interrupted.person_id, housekeeper.pk)
        self.assertEqual(interrupted.simulation_time, visit.deadline_at)

        boundary = run.boundaries.order_by("-sequence").first()
        self.assertEqual(list(boundary.decisions.values_list("person__code", flat=True)),
                         [housekeeper.code])

        request = boundary.decisions.get(person=housekeeper)
        packet = DecisionPacket.model_validate(request.packet)
        options = [option for option in packet.options if isinstance(option, RoomVisitAccessOption)]
        self.assertEqual({option.action for option in options}, set(RoomVisitAccessActionName))
        self.assertFalse(any(isinstance(option, StaffWorkOption) for option in packet.options))
        request.answer = {"option_id": next(option.id for option in options
                                            if option.action == RoomVisitAccessActionName.LEAVE)}
        request.status = DecisionRequest.Status.ANSWERED
        request.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertTrue(StaffTaskResponse.objects.filter(task=task, person=housekeeper,
                                                         deferred_until__gt=run.simulation_time).exists())
        self.assertTrue(run.events.filter(kind=RoomVisitEventName.SKIPPED.value,
                                          actors=[housekeeper.code]).exists())
        cancelled, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value,
        )
        self.assertEqual(cancelled.person_id, housekeeper.pk)
        self.assertEqual(cancelled.causal_event_sequence,
                         run.events.get(kind=RoomVisitEventName.SKIPPED.value).sequence)


    def test_work_key_entry_records_occupancy_only_in_the_housekeepers_knowledge(self):
        (run, housekeeper, guest, task, activity, visit, boundary, decision,
         packet) = self._expired_room_visit(guest_remains_in_room=True)
        selected = next(option for option in packet.options
                        if isinstance(option, RoomVisitAccessOption)
                        and option.action == RoomVisitAccessActionName.USE_KEY)
        decision.answer = {"option_id": selected.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        observed = Evidence.objects.get(owner=housekeeper, subject_code=task.target.code,
                                        predicate="occupancy", source="housekeeping_work_key_entry")
        self.assertEqual(observed.value, "occupied")
        self.assertEqual(observed.kind, EvidenceKind.OBSERVED.value)
        self.assertEqual(observed.event.kind, RoomVisitEventName.ACCESS_BLOCKED.value)
        self.assertFalse(Evidence.objects.filter(owner=guest, pk=observed.pk).exists())
        self.assertEqual(visit.status, RoomVisitRequest.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        cancelled, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.CANCELLED.value,
        )
        self.assertEqual(cancelled.person_id, housekeeper.pk)
        retry = run.boundaries.order_by("-sequence").first().decisions.get(person=housekeeper)
        retry_packet = DecisionPacket.model_validate(retry.packet)
        self.assertTrue(any(item.subject_id == task.target.code and item.value == "occupied"
                            for item in retry_packet.known_evidence))


    def test_work_key_entry_to_room_now_empty_starts_timed_cleaning(self):
        (run, _housekeeper, _guest, task, activity, visit, boundary, decision,
         packet) = self._expired_room_visit(guest_remains_in_room=False)
        selected = next(option for option in packet.options
                        if isinstance(option, RoomVisitAccessOption)
                        and option.action == RoomVisitAccessActionName.USE_KEY)
        decision.answer = {"option_id": selected.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner, activity.person)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        self.assertGreater(activity.due_at, run.simulation_time)
        resumed, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.RESUMED.value,
        )
        self.assertEqual(resumed.person_id, activity.person_id)
        self.assertEqual(resumed.payload["from_status"], Activity.Status.INTERRUPTED)
        self.assertEqual(resumed.payload["to_status"], Activity.Status.RUNNING)
        self.assertFalse(Evidence.objects.filter(owner=activity.person, subject_code=task.target.code,
                                                 predicate="occupancy").exists())


    def test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once(self):
        run = create_storm_hotel_run(person_count=20, seed=20261241, provider="scripted")
        run.people.update(hunger=0, thirst=0, fatigue=0, recreation=0, perceived_danger=0)
        housekeeper = run.people.get(job_code="housekeeper")
        task = _add_room_cleaning_fixture(run)
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        occupants = list(run.people.filter(role=Person.Role.GUEST, location=task.target).order_by("code"))
        boundary = freeze_legacy_decisions(run, person_codes=[person.code for person in occupants])
        for decision in boundary.decisions.all():
            packet = DecisionPacket.model_validate(decision.packet)
            allow = next(option for option in packet.options
                         if isinstance(option, RoomVisitResponseOption)
                         and option.action == RoomVisitResponseActionName.ALLOW)
            decision.answer = {"option_id": allow.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        _apply_boundary(boundary.id)

        visit.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertEqual(visit.active_task_id, None)
        resumed, = run.events.filter(
            activity_pk=activity.pk, kind=ActivityEventName.RESUMED.value,
        )
        self.assertEqual(resumed.person_id, housekeeper.pk)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.stage, ActivityStageName.SERVICE.value)
        started_at = run.simulation_time

        runtime = create_run_runtime(run)
        result = advance_run(run, runtime=runtime)

        run.refresh_from_db()
        activity.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual(result["simulation_time"], started_at + activity.duration_seconds)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(activity.completed_at, result["simulation_time"])
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(task.completed_at, result["simulation_time"])
        self.assertEqual(run.events.filter(kind=RoomVisitEventName.CLEANING_STARTED.value).count(), 1)
        self.assertEqual(run.events.filter(kind=StaffWorkEventName.COMPLETED.value,
                                           actors=[housekeeper.code]).count(), 1)
        history = serialize_person(run, housekeeper.code)["room_visits"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["latest_outcome"]["event_kind"],
                         StaffWorkEventName.COMPLETED.value)
        self.assertEqual(history[0]["latest_outcome"]["outcome"],
                         STAFF_WORK_DEFINITIONS[StaffWorkName.GUEST_ROOM_CLEANING].completion_outcome)


    def test_room_visit_response_at_exact_deadline_is_rejected(self):
        run = create_storm_hotel_run(person_count=20, seed=20261244, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guest = run.people.filter(role=Person.Role.GUEST).order_by("code").first()
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk=guest.pk).update(location=other_room)
        guest.location = task.target
        guest.save(update_fields=["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code])
        decision = boundary.decisions.get(person=guest)
        packet = DecisionPacket.model_validate(decision.packet)
        allow = next(option for option in packet.options
                     if isinstance(option, RoomVisitResponseOption)
                     and option.action == RoomVisitResponseActionName.ALLOW)
        decision.answer = {"option_id": allow.id}
        decision.status = DecisionRequest.Status.ANSWERED
        decision.save(update_fields=["answer", "status"])
        run.simulation_time = visit.deadline_at
        run.save(update_fields=["simulation_time"])

        with self.assertRaisesRegex(DecisionError, "no longer awaiting this response"):
            _apply_boundary(boundary.id)

        visit.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.PENDING)
        self.assertEqual(visit.responses.get(person=guest).status, RoomVisitResponse.Status.PENDING)


    def test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events(self):
        run = create_storm_hotel_run(person_count=20, seed=20261245, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        task = _add_room_cleaning_fixture(run)
        other_room = run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first()
        run.people.filter(role=Person.Role.GUEST).exclude(pk__in=[guest.pk for guest in guests]).update(
            location=other_room,
        )
        Person.objects.filter(pk__in=[guest.pk for guest in guests]).update(location=task.target)
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        arrival = WorldEvent.objects.create(
            run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
            simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
            actors=[housekeeper.code], location=task.target,
            payload={"activity_id": str(activity.pk), "task_id": task.code},
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time, arrival_event=arrival,
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        decisions = list(boundary.decisions.select_related("person").order_by("person_id"))
        for index, decision in enumerate(decisions):
            packet = DecisionPacket.model_validate(decision.packet)
            if index == 0:
                allow = next(option for option in packet.options
                             if isinstance(option, RoomVisitResponseOption)
                             and option.action == RoomVisitResponseActionName.ALLOW)
                decision.answer = {"option_id": allow.id}
            else:
                decision.answer = {"option_id": "not-a-frozen-option"}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        with self.assertRaisesRegex(DecisionError, "Stored answer no longer matches frozen options"):
            _apply_boundary(boundary.id)

        visit.refresh_from_db()
        boundary.refresh_from_db()
        responses = {item.person.code: item.status for item in visit.responses.select_related("person")}
        self.assertEqual(responses, {guest.code: RoomVisitResponse.Status.PENDING for guest in guests})
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.RESPONSE_RECORDED.value).exists())
        self.assertEqual(list(boundary.decisions.values_list("status", flat=True)),
                         [DecisionRequest.Status.ANSWERED, DecisionRequest.Status.ANSWERED])


    def test_room_visit_request_interrupts_only_present_guests_and_freezes_private_choices(self):
        run = create_storm_hotel_run(person_count=20, seed=20261231, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:3])
        task = _add_room_cleaning_fixture(run)
        target = task.target
        other_room = run.locations.exclude(pk=target.pk).filter(code__startswith="room-").first()
        guests[0].location = target
        guests[1].location = target
        guests[2].location = other_room
        Person.objects.bulk_update(guests, ["location"])
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + 600,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        guest_activity = Activity.objects.create(
            run=run, person=guests[0], kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="read", status=Activity.Status.RUNNING, origin=target, target=target,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value, created_sequence=2,
            started_at=run.simulation_time, due_at=run.simulation_time + 240,
            duration_seconds=1200, remaining_seconds=240, open_token=guests[0].code,
        )
        other_activity = Activity.objects.create(
            run=run, person=guests[2], kind=ActivityKindName.PERSONAL_ACTIVITY.value,
            activity_code="read", status=Activity.Status.RUNNING, origin=other_room, target=other_room,
            route=[], route_index=0, stage=ActivityStageName.SERVICE.value, created_sequence=3,
            started_at=run.simulation_time, due_at=run.simulation_time + 240,
            duration_seconds=1200, remaining_seconds=240, open_token=guests[2].code,
        )

        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time,
            arrival_event=WorldEvent.objects.create(
                run=run, sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
                simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
                actors=[housekeeper.code], location=target,
                payload={"activity_id": str(activity.pk), "task_id": task.code},
            ),
        )
        guest_activity.refresh_from_db()
        other_activity.refresh_from_db()
        self.assertEqual(guest_activity.status, Activity.Status.INTERRUPTED)
        self.assertIsNone(guest_activity.open_token)
        self.assertEqual(guest_activity.remaining_seconds, 240)
        self.assertEqual(other_activity.status, Activity.Status.RUNNING)
        self.assertEqual(set(visit.responses.values_list("person__code", flat=True)),
                         {guests[0].code, guests[1].code})
        self.assertEqual(visit.status, RoomVisitRequest.Status.PENDING)
        self.assertEqual(visit.deadline_at, run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS)
        self.assertEqual(visit.causal_event.kind, RoomVisitEventName.REQUESTED.value)
        self.assertEqual(visit.causal_event.causal_decision_id, activity.causal_decision_id)

        request_evidence = list(Evidence.objects.filter(
            event=visit.causal_event, predicate=EvidencePredicate.ROOM_VISIT_REQUEST.value,
        ).select_related("owner"))
        self.assertEqual({item.owner_id for item in request_evidence},
                         {housekeeper.pk, guests[0].pk, guests[1].pk})
        self.assertNotIn(guests[2].pk, {item.owner_id for item in request_evidence})
        self.assertTrue(all(item.value["request_id"] == visit.code for item in request_evidence))

        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        requests = {item.person.code: DecisionPacket.model_validate(item.packet)
                    for item in boundary.decisions.select_related("person")}
        frozen_packets = {item.person.code: item.packet
                          for item in boundary.decisions.select_related("person")}
        self.assertEqual(set(requests), {guests[0].code, guests[1].code})
        for packet in requests.values():
            response_options = [option for option in packet.options
                                if isinstance(option, RoomVisitResponseOption)]
            self.assertEqual({option.action for option in response_options},
                             set(RoomVisitResponseActionName))
            self.assertTrue(all(option.request_id == visit.code for option in response_options))
            self.assertNotIn(housekeeper.name, packet.model_dump_json())
            self.assertIn(visit.causal_event.sequence,
                          {item.source_event_sequence for item in packet.known_evidence})
        self.assertNotIn(guests[1].name, requests[guests[0].code].model_dump_json())
        self.assertNotIn(guests[0].name, requests[guests[1].code].model_dump_json())

        selected_actions = {guests[0].code: RoomVisitResponseActionName.IGNORE,
                            guests[1].code: RoomVisitResponseActionName.REFUSE}
        for person_code, packet in requests.items():
            decision = boundary.decisions.get(person__code=person_code)
            selected = next(option for option in packet.options
                            if isinstance(option, RoomVisitResponseOption)
                            and option.action == selected_actions[person_code])
            decision.answer = {"option_id": selected.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])
        _apply_boundary(boundary.id)

        responses = {response.person.code: response.status for response in visit.responses.select_related("person")}
        self.assertEqual(responses, {
            guests[0].code: RoomVisitResponse.Status.IGNORED,
            guests[1].code: RoomVisitResponse.Status.REFUSED,
        })
        response_events = list(run.events.filter(
            kind=RoomVisitEventName.RESPONSE_RECORDED.value).order_by("sequence"))
        self.assertEqual({event.actors[0] for event in response_events},
                         {guests[0].code, guests[1].code})
        self.assertEqual({event.payload["room_visit_response"] for event in response_events},
                         {RoomVisitResponseActionName.IGNORE.value, RoomVisitResponseActionName.REFUSE.value})
        for event in response_events:
            evidence = Evidence.objects.get(
                event=event, owner__code=event.actors[0],
                predicate=EvidencePredicate.ROOM_VISIT_RESPONSE.value,
            )
            self.assertEqual(evidence.value["action"], event.payload["room_visit_response"])
            self.assertEqual(evidence.value["request_id"], visit.code)
            self.assertFalse(Evidence.objects.filter(event=event).exclude(
                owner__code=event.actors[0],
            ).exists())
        self.assertEqual({code: boundary.decisions.get(person__code=code).packet
                          for code in frozen_packets}, frozen_packets)
        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.REFUSED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.PERMISSION_NOT_GRANTED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event__kind=RoomVisitEventName.REFUSED.value, owner__in=guests,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())
        visit.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(visit.status, RoomVisitRequest.Status.RESOLVED)
        self.assertIsNone(visit.active_task_id)
        self.assertEqual(activity.status, Activity.Status.CANCELLED)
        self.assertEqual(task.status, StaffTask.Status.AVAILABLE)
        self.assertIsNone(task.owner_id)
        self.assertTrue(StaffTaskResponse.objects.filter(task=task, person=housekeeper,
                                                         deferred_until__gt=run.simulation_time).exists())
        refusal = run.events.get(kind=RoomVisitEventName.REFUSED.value)
        self.assertEqual(refusal.payload["outcome"], "access_refused")
        retry_request = run.boundaries.order_by("sequence").last().decisions.get(person=housekeeper)
        retry_packet = DecisionPacket.model_validate(retry_request.packet)
        self.assertIn(refusal.sequence,
                      {item.source_event_sequence for item in retry_packet.known_evidence})


    def test_all_occupants_allowed_is_a_housekeeper_only_aggregate_result(self):
        run = create_storm_hotel_run(person_count=20, seed=20261246, provider="scripted")
        housekeeper = run.people.get(job_code="housekeeper")
        guests = list(run.people.filter(role=Person.Role.GUEST).order_by("code")[:2])
        task = _add_room_cleaning_fixture(run)
        Person.objects.filter(role=Person.Role.GUEST).exclude(
            pk__in=[guest.pk for guest in guests],
        ).update(location=run.locations.exclude(pk=task.target_id).filter(code__startswith="room-").first())
        Person.objects.filter(pk__in=[guest.pk for guest in guests]).update(location=task.target)
        task.status = StaffTask.Status.CLAIMED
        task.owner = housekeeper
        task.save(update_fields=["status", "owner"])
        activity = Activity.objects.create(
            run=run, person=housekeeper, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.WAITING_ACCESS,
            origin=housekeeper.location, target=task.target, route=[], route_index=0,
            stage=ActivityStageName.ACCESS_CHECK.value, created_sequence=1,
            started_at=run.simulation_time, due_at=run.simulation_time + ROOM_VISIT_RESPONSE_WINDOW_SECONDS,
            duration_seconds=600, remaining_seconds=600, open_token=housekeeper.code,
            staff_task=task,
        )
        visit = create_room_visit_request(
            run=run, requester=housekeeper, task=task, activity=activity,
            requested_at=run.simulation_time,
            arrival_event=WorldEvent.objects.create(
                run=run, sequence=run.events.order_by("-sequence").first().sequence + 1,
                simulation_time=run.simulation_time, kind=RoomVisitEventName.ARRIVED.value,
                actors=[housekeeper.code], location=task.target,
            ),
        )
        boundary = freeze_legacy_decisions(run, person_codes=[guest.code for guest in guests])
        for decision in boundary.decisions.select_related("person"):
            packet = DecisionPacket.model_validate(decision.packet)
            option = next(item for item in packet.options
                          if isinstance(item, RoomVisitResponseOption)
                          and item.action == RoomVisitResponseActionName.ALLOW)
            decision.answer = {"option_id": option.id}
            decision.status = DecisionRequest.Status.ANSWERED
            decision.save(update_fields=["answer", "status"])

        with patch("world.services.Evidence.objects.create", side_effect=IntegrityError("simulated")):
            with self.assertRaises(IntegrityError):
                _apply_boundary(boundary.id)

        boundary.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(boundary.status, Boundary.Status.FROZEN)
        self.assertEqual(activity.status, Activity.Status.WAITING_ACCESS)
        self.assertFalse(run.events.filter(kind=RoomVisitEventName.RESPONSE_RECORDED.value).exists())
        self.assertEqual(visit.responses.filter(status=RoomVisitResponse.Status.PENDING).count(), 2)

        _apply_boundary(boundary.id)

        result = Evidence.objects.get(
            event__kind=RoomVisitEventName.CLEANING_STARTED.value,
            owner=housekeeper, predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        )
        self.assertEqual(result.value, {
            "request_id": visit.code,
            "outcome": RoomVisitExperienceOutcome.ALL_OCCUPANTS_ALLOWED.value,
        })
        self.assertFalse(Evidence.objects.filter(
            event=result.event, owner__in=guests,
            predicate=EvidencePredicate.ROOM_VISIT_RESULT.value,
        ).exists())
