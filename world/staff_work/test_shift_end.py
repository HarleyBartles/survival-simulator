from django.db.models import Max
from django.test import TestCase

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.codex import (
    ActivityEventName, ActivityKindName, ActivityStageName, DecisionPacket,
    IntentionChoiceOption, StaffJobName,
    StaffScheduleEventName, StaffScheduleName, StaffWorkEventName, StaffWorkName,
)
from world.models import Activity, Boundary, DecisionRequest, Person, Run, StaffTask, WorldEvent
from world.scenario import create_storm_hotel_run
from world.services import _apply_boundary, advance_run, create_run_runtime


class StaffWorkShiftEndTests(TestCase):
    def test_persisted_running_activity_finishes_after_shift_end_from_sql_reconstruction(self):
        """Isolate the persisted in-progress contract after acceptance has occurred."""
        run = create_storm_hotel_run(person_count=12, seed=20261234, provider="scripted")
        shift_end = ((run.simulation_time // 86_400) + 1) * 86_400 + 18 * 3_600
        started_at = shift_end - 1
        room = run.locations.filter(party_code__gt="").order_by("code").first()
        owner = next(person for person in run.people.filter(
            role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
        ).order_by("code") if not Activity.objects.filter(
            run=run, person=person, status__in=OPEN_ACTIVITY_STATUSES,
        ).exists() and not StaffTask.objects.filter(run=run, owner=person).exists())
        owner.location = room
        owner.staff_schedule_code = StaffScheduleName.DAY_HOUSEKEEPER.value
        owner.known_location_codes = sorted(set(owner.known_location_codes) | {room.code})
        owner.save(update_fields=["location", "staff_schedule_code", "known_location_codes"])

        run.simulation_time = started_at
        run.status = Run.Status.RUNNING
        run.save(update_fields=["simulation_time", "status"])
        task = StaffTask.objects.create(
            run=run, code="accepted-cleaning-crosses-shift-end",
            template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.CLAIMED, target=room,
            available_at=started_at - 600, expires_at=shift_end, owner=owner,
        )
        accepted = WorldEvent.objects.create(
            run=run,
            sequence=(run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1,
            simulation_time=started_at,
            kind=StaffWorkEventName.ACCEPTED.value,
            actors=[owner.code], location=room,
            payload={"task_id": task.code, "task_code": task.template_code},
        )
        task.causal_event = accepted
        task.save(update_fields=["causal_event"])
        activity = Activity.objects.create(
            run=run, person=owner, kind=ActivityKindName.STAFF_WORK.value,
            activity_code=task.template_code, status=Activity.Status.RUNNING,
            origin=room, target=room, route=[], route_index=0,
            stage=ActivityStageName.SERVICE.value,
            created_sequence=(run.activities.aggregate(value=Max("created_sequence"))["value"] or 0) + 1,
            started_at=started_at, due_at=shift_end + 120,
            duration_seconds=121, remaining_seconds=121,
            open_token=owner.code, staff_task=task,
        )

        result = advance_run(run, runtime=create_run_runtime(run))

        run.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertEqual(result["simulation_time"], shift_end)
        self.assertTrue(run.events.filter(
            kind=StaffScheduleEventName.SHIFT_ENDED.value,
            simulation_time=shift_end,
            actors=[owner.code],
        ).exists())
        self.assertEqual(task.status, StaffTask.Status.CLAIMED)
        self.assertEqual(task.owner_id, owner.pk)
        self.assertEqual(task.expires_at, shift_end)
        self.assertEqual(activity.status, Activity.Status.RUNNING)
        self.assertEqual(activity.due_at, shift_end + 120)

        boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
        if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
            for request in boundary.decisions.all():
                packet = DecisionPacket.model_validate(request.packet)
                option = next((item for item in packet.options
                               if isinstance(item, IntentionChoiceOption)), packet.options[0])
                request.answer = {"option_id": option.id}
                request.status = DecisionRequest.Status.ANSWERED
                request.save(update_fields=["answer", "status"])
            _apply_boundary(boundary.pk)

        result = None
        for _ in range(100):
            run.refresh_from_db()
            task.refresh_from_db()
            if task.status == StaffTask.Status.COMPLETE:
                break
            boundary = Boundary.objects.filter(run=run).order_by("-sequence").first()
            if boundary and boundary.status not in (Boundary.Status.APPLIED, Boundary.Status.STALE):
                for request in boundary.decisions.all():
                    packet = DecisionPacket.model_validate(request.packet)
                    option = next((item for item in packet.options
                                   if isinstance(item, IntentionChoiceOption)), packet.options[0])
                    request.answer = {"option_id": option.id}
                    request.status = DecisionRequest.Status.ANSWERED
                    request.save(update_fields=["answer", "status"])
                _apply_boundary(boundary.pk)
                continue
            result = advance_run(run, runtime=create_run_runtime(run))
        else:
            self.fail("The persisted staff task did not reach completion after shift end")

        run.refresh_from_db()
        task.refresh_from_db()
        activity.refresh_from_db()
        self.assertIsNotNone(result)
        self.assertEqual(result["simulation_time"], shift_end + 120)
        self.assertEqual(task.status, StaffTask.Status.COMPLETE)
        self.assertEqual(task.completed_at, shift_end + 120)
        self.assertEqual(task.expires_at, shift_end)
        self.assertIsNone(task.owner_id)
        self.assertEqual(activity.status, Activity.Status.COMPLETE)
        self.assertEqual(activity.completed_at, shift_end + 120)
        self.assertEqual(run.events.filter(
            kind=StaffWorkEventName.COMPLETED.value,
            payload__activity_id=activity.pk,
        ).count(), 1)
        self.assertEqual(run.events.filter(
            kind=ActivityEventName.COMPLETED.value,
            payload__activity_id=activity.pk,
        ).count(), 1)
