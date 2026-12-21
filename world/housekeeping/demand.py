"""Daily guest-room housekeeping demand persistence, owned by the caller's Run transaction."""

from django.db.models import Q

from world.codex import ActivityFailureReason, StaffWorkEventName, StaffWorkName
from world.models import Location, StaffTask, WorldEvent
from world.housekeeping.rollover import (
    close_housekeeping_task,
    available_event_actors,
    generation_due,
    history_coverage_complete,
    failed_cleaning_attempt_event,
    reconcile_failed_cleaning_tasks,
    room_has_current_demand,
    running_service_activity,
)


def ensure_housekeeping_work(run, *, next_event_sequence, open_activity_statuses):
    """Reconcile failed cleaning and generate daily room obligations from SQL facts."""
    now = run.simulation_time
    recovered, actors = reconcile_failed_cleaning_tasks(
        run,
        at=now,
        next_event_sequence=next_event_sequence,
        open_activity_statuses=open_activity_statuses,
    )
    if not generation_due(run, now):
        return recovered, actors
    history_complete = history_coverage_complete(run, now)
    created = list(recovered)
    for room in Location.objects.filter(run=run).exclude(party_code="").order_by("code"):
        needs_replacement = room_has_current_demand(
            run, room, now, history_complete=history_complete,
        )
        code = f"guest_room_cleaning:{room.code}:{now:010d}"
        if StaffTask.objects.filter(run=run, code=code).exists():
            continue
        old_tasks = list(StaffTask.objects.select_for_update().filter(
            run=run, target=room, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).filter(Q(status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                               StaffTask.Status.OFFERED, StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED))
                 | Q(status=StaffTask.Status.EXPIRED, expires_at=now)).select_related("owner"))
        running = next((task for task in old_tasks if running_service_activity(task) is not None), None)
        if running is not None:
            if running.expires_at != now + 86_400:
                running.expires_at = now + 86_400
                running.save(update_fields=["expires_at"])
            for duplicate in old_tasks:
                if duplicate.pk != running.pk:
                    close_housekeeping_task(
                        run,
                        duplicate,
                        at=now,
                        next_event_sequence=next_event_sequence,
                        replacement_task_code=running.code,
                        open_activity_statuses=open_activity_statuses,
                    )
            continue

        completed_at_cutoff = run.events.filter(
            kind=StaffWorkEventName.COMPLETED.value,
            location=room,
            simulation_time=now,
            payload__task_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        ).exists()
        replacement_code = code if needs_replacement and not completed_at_cutoff else None
        causal = None
        for old in old_tasks:
            if old.status == StaffTask.Status.EXPIRED and old.expires_at != now:
                continue
            failure_event = failed_cleaning_attempt_event(old)
            closure_reason = None
            if (not needs_replacement and failure_event is not None
                    and failure_event.payload.get("reason_code")
                    == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value):
                closure_reason = "physical_door_locked_no_demand"
            closed = close_housekeeping_task(
                run,
                old,
                at=now,
                next_event_sequence=next_event_sequence,
                replacement_task_code=replacement_code,
                open_activity_statuses=open_activity_statuses,
                closure_reason=closure_reason,
                failure_event=failure_event,
            )
            if closed is not None:
                causal = closed

        if replacement_code is None:
            continue
        task_actors = available_event_actors(run, now, open_activity_statuses)
        event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence(run), simulation_time=now,
            kind=StaffWorkEventName.AVAILABLE.value,
            actors=task_actors,
            location=room,
            causal_event_sequence=causal.sequence if causal else None,
            payload={"task_id": code, "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                     "available_at": now},
        )
        task = StaffTask.objects.create(
            run=run, code=code, template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
            status=StaffTask.Status.AVAILABLE, target=room, available_at=now,
            expires_at=now + 86_400, causal_event=event,
        )
        actors.update(event.actors)
        created.append(task)
    return created, actors
