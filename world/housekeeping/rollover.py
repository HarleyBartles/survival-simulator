"""Persisted cleaning-task transitions at cutoffs and after activity failure."""

from django.db.models import Max, Q

from world.codex import (
    ActivityEventName,
    ActivityStageName,
    ActivityFailureReason,
    ActivityName,
    HousekeepingDemandEventName,
    PersonHistoryEventName,
    StaffDutyStateName,
    StaffJobName,
    StaffWorkEventName,
    StaffWorkName,
    StaffWorkOfferStatusName,
    activity_is_interruptible,
    staff_duty_context,
)
from world.models import (
    Activity,
    Person,
    RoomVisitRequest,
    RoomVisitResponse,
    StaffTask,
    StaffWorkOffer,
    WorldEvent,
)
from world.run_schedule import run_schedule_for
from world.scenario_contract import LIVE_START


DAY_SECONDS = 86_400


def generation_due(run, at):
    return (at % DAY_SECONDS == 21_600 and run.events.filter(
        simulation_time=at,
        kind=HousekeepingDemandEventName.GENERATION_DUE.value,
    ).exists())


def running_service_activity(task):
    if task.status != StaffTask.Status.CLAIMED or task.owner_id is None:
        return None
    return task.activities.filter(
        person_id=task.owner_id,
        activity_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        status=Activity.Status.RUNNING,
        stage=ActivityStageName.SERVICE.value,
    ).order_by("-id").first()


def history_coverage_complete(run, at):
    same_tick_use_sequence = run.events.filter(
        simulation_time=at,
        kind__in=(PersonHistoryEventName.INITIALIZED.value, PersonHistoryEventName.ARRIVED.value),
        person__role=Person.Role.GUEST, location__party_code__gt="",
    ).aggregate(value=Max("sequence"))["value"] or 0
    return (run.history_contract_version == 1
            and run.history_coverage_from is not None
            and run.history_coverage_from <= LIVE_START
            and run.history_coverage_through is not None
            and run.history_coverage_through >= at
            and run.history_coverage_through_sequence is not None
            and run.history_coverage_through_sequence >= same_tick_use_sequence)


def room_has_current_demand(run, room, at, *, history_complete):
    return room_demand_state(run, room, at, history_complete=history_complete) is True


def room_demand_state(run, room, at, *, history_complete):
    """Return True for established demand, False for proven absence, else unknown."""
    if Person.objects.filter(run=run, role=Person.Role.GUEST, location=room).exists():
        return True
    if not history_complete:
        return None
    last_clean = run.events.filter(
        kind=StaffWorkEventName.COMPLETED.value, location=room,
    ).order_by("-simulation_time", "-sequence").first()
    uses = run.events.filter(
        kind__in=(PersonHistoryEventName.INITIALIZED.value, PersonHistoryEventName.ARRIVED.value),
        person__role=Person.Role.GUEST, location=room,
    )
    if last_clean:
        uses = uses.filter(Q(simulation_time__gt=last_clean.simulation_time)
                           | Q(simulation_time=last_clean.simulation_time,
                               sequence__gt=last_clean.sequence))
    return uses.exists()


def task_has_recorded_outcome(run, task):
    """Missed/superseded or completed events resolve a task despite stale status."""
    return run.events.filter(
        kind__in=(HousekeepingDemandEventName.MISSED.value,
                  StaffWorkEventName.COMPLETED.value),
        payload__task_id=task.code,
    ).exists()


def available_event_actors(run, at, open_activity_statuses):
    break_windows = run_schedule_for(run).staff_breaks
    eligible = []
    for person in Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
    ).select_related("supervisor").order_by("code"):
        if (not person.staff_schedule_code
                or staff_duty_context(person.staff_schedule_code, at, break_windows)[1]
                != StaffDutyStateName.ON_SHIFT):
            continue
        activities = Activity.objects.filter(
            run=run, person=person, status__in=open_activity_statuses,
        ).only("activity_code", "status", "wait_reason")
        if any(activity.activity_code == ActivityName.SLEEP.value
               or not activity_is_interruptible(activity.activity_code, activity.status,
                                                activity.wait_reason)
               for activity in activities):
            continue
        eligible.append(person)
    codes = {person.code for person in eligible}
    codes.update(person.supervisor.code for person in eligible if person.supervisor_id)
    return sorted(codes)


def _failed_cleaning_event(activity):
    return WorldEvent.objects.filter(
        activity_pk=activity.pk,
        kind=ActivityEventName.FAILED.value,
    ).order_by("-sequence").first()


def _failed_physical_door_event(activity):
    failure = _failed_cleaning_event(activity)
    if (failure is not None
            and failure.payload.get("reason_code") == ActivityFailureReason.PHYSICAL_DOOR_LOCKED.value):
        return failure
    return None


def carry_forward_paused_cleaning_task(run, task, activity, *, at, next_event_sequence,
                                       open_activity_statuses):
    """Keep one unknown-history obligation without reviving its interrupted attempt."""
    reason = "unfinished_paused_attempt_carried_forward"
    existing = WorldEvent.objects.filter(
        run=run, simulation_time=at, kind=StaffWorkEventName.AVAILABLE.value,
        payload__task_id=task.code, payload__reason=reason,
    ).order_by("sequence").first()
    if existing is not None:
        return existing

    interruption = WorldEvent.objects.filter(
        run=run, activity_pk=activity.pk, kind=ActivityEventName.INTERRUPTED.value,
    ).order_by("-sequence").first()
    if interruption is None:
        return None

    StaffWorkOffer.objects.filter(
        run=run, status=StaffWorkOfferStatusName.PENDING.value,
        candidate_task_codes__contains=[task.code],
    ).update(status=StaffWorkOfferStatusName.EXPIRED.value, active_key=None)
    for visit in RoomVisitRequest.objects.select_for_update().filter(
            task=task, status=RoomVisitRequest.Status.PENDING):
        visit.status = RoomVisitRequest.Status.CANCELLED
        visit.active_task = None
        visit.save(update_fields=["status", "active_task"])
        visit.responses.filter(status=RoomVisitResponse.Status.PENDING).update(
            status=RoomVisitResponse.Status.IGNORED,
            responded_at=at,
        )

    event = WorldEvent.objects.create(
        run=run,
        sequence=next_event_sequence(run),
        simulation_time=at,
        kind=StaffWorkEventName.AVAILABLE.value,
        actors=available_event_actors(run, at, open_activity_statuses),
        location=task.target,
        causal_event_sequence=interruption.sequence,
        payload={
            "task_id": task.code,
            "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
            "available_at": at,
            "reason": reason,
            "activity_id": str(activity.pk),
            "outcome": "unfinished_obligation_retained",
        },
    )
    task.status = StaffTask.Status.AVAILABLE
    task.owner = task.offered_by = task.offered_to = None
    task.offer_expires_at = task.review_at = None
    task.review_decision = None
    task.expires_at = at + DAY_SECONDS
    task.causal_event = event
    task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                             "offer_expires_at", "review_at", "review_decision",
                             "expires_at", "causal_event"])
    return event


def failed_cleaning_attempt_event(task):
    if task.owner_id is None:
        return None
    activity = task.activities.order_by("-id").first()
    if (activity is None or activity.status != Activity.Status.FAILED
            or activity.person_id != task.owner_id
            or activity.activity_code != StaffWorkName.GUEST_ROOM_CLEANING.value):
        return None
    return _failed_cleaning_event(activity)


def reconcile_failed_cleaning_tasks(run, *, at, next_event_sequence, open_activity_statuses):
    """Return only persisted locked-door failures to the existing D1 work queue."""
    at_generation_due = generation_due(run, at)

    changed_tasks, actors = [], set()
    tasks = StaffTask.objects.select_for_update().filter(
        run=run,
        template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        status=StaffTask.Status.CLAIMED,
        owner__isnull=False,
    ).select_related("owner", "target").order_by("target__code", "code")
    eligible_actors = None
    history_complete = history_coverage_complete(run, at)
    for task in tasks:
        activity = task.activities.order_by("-id").first()
        if (activity is None or activity.status != Activity.Status.FAILED
                or activity.person_id != task.owner_id
                or activity.activity_code != StaffWorkName.GUEST_ROOM_CLEANING.value):
            continue
        failure = _failed_physical_door_event(activity)
        if failure is None:
            continue
        demand_state = room_demand_state(run, task.target, at, history_complete=history_complete)
        if at_generation_due and demand_state is not None:
            continue
        if demand_state is False:
            owner_code = task.owner.code
            close_housekeeping_task(
                run,
                task,
                at=at,
                next_event_sequence=next_event_sequence,
                replacement_task_code=None,
                open_activity_statuses=open_activity_statuses,
                closure_reason="physical_door_locked_no_demand",
                failure_event=failure,
            )
            actors.add(owner_code)
            continue

        if task.expires_at <= at and demand_state is not None:
            owner_code = task.owner.code
            close_housekeeping_task(
                run,
                task,
                at=at,
                next_event_sequence=next_event_sequence,
                replacement_task_code=None,
                open_activity_statuses=open_activity_statuses,
                closure_reason="physical_door_locked_horizon_closed",
                failure_event=failure,
            )
            actors.add(owner_code)
            continue

        if eligible_actors is None:
            eligible_actors = available_event_actors(run, at, open_activity_statuses)
        event_actors = sorted(set(eligible_actors) | {task.owner.code})
        available = WorldEvent.objects.create(
            run=run,
            sequence=next_event_sequence(run),
            simulation_time=at,
            kind=StaffWorkEventName.AVAILABLE.value,
            actors=event_actors,
            location=task.target,
            causal_event_sequence=failure.sequence,
            payload={
                "task_id": task.code,
                "task_code": StaffWorkName.GUEST_ROOM_CLEANING.value,
                "available_at": at,
                "reason": "physical_door_locked",
                "failure_event_sequence": failure.sequence,
            },
        )
        task.status = StaffTask.Status.AVAILABLE
        task.owner = None
        task.causal_event = available
        if task.expires_at <= at:
            task.expires_at = at + DAY_SECONDS
        task.review_at = None
        task.review_decision = None
        task.save(update_fields=["status", "owner", "causal_event", "expires_at",
                                 "review_at", "review_decision"])
        changed_tasks.append(task)
        actors.update(event_actors)
    return changed_tasks, actors


def close_housekeeping_task(run, task, *, at, next_event_sequence,
                            replacement_task_code, open_activity_statuses,
                            closure_reason=None, failure_event=None,
                            causal_event=None, closure_actors=None):
    """Close one non-running obligation and preserve its causal cancellation order."""
    if run.events.filter(
            simulation_time=at,
            kind=HousekeepingDemandEventName.MISSED.value,
            payload__task_id=task.code,
    ).exists():
        return None
    reason = (closure_reason or ("daily_demand_replaced" if replacement_task_code
                                 else "daily_demand_closed_no_demand"))
    activity_reason = "housekeeping_task_replaced" if replacement_task_code else reason
    causal_parent = causal_event or failure_event
    causal = WorldEvent.objects.create(
        run=run,
        sequence=next_event_sequence(run),
        simulation_time=at,
        kind=HousekeepingDemandEventName.MISSED.value,
        actors=(closure_actors if closure_actors is not None else
                [task.owner.code] if task.owner_id else []),
        location=task.target,
        causal_event_sequence=causal_parent.sequence if causal_parent else None,
        payload={
            "task_id": task.code,
            "reason": reason,
            **({"failure_event_sequence": failure_event.sequence,
                "failure_reason_code": failure_event.payload.get("reason_code")}
               if failure_event else {}),
            **({"replacement_task_id": replacement_task_code} if replacement_task_code else {}),
        },
    )
    StaffWorkOffer.objects.filter(
        run=run,
        status=StaffWorkOfferStatusName.PENDING.value,
        candidate_task_codes__contains=[task.code],
    ).update(status=StaffWorkOfferStatusName.EXPIRED.value, active_key=None)
    for visit in RoomVisitRequest.objects.select_for_update().filter(
            task=task, status=RoomVisitRequest.Status.PENDING):
        visit.status = RoomVisitRequest.Status.CANCELLED
        visit.active_task = None
        visit.save(update_fields=["status", "active_task"])
        visit.responses.filter(status=RoomVisitResponse.Status.PENDING).update(
            status=RoomVisitResponse.Status.IGNORED,
            responded_at=at,
        )
    for activity in Activity.objects.select_for_update().filter(
            staff_task=task, status__in=open_activity_statuses):
        if (activity.status == Activity.Status.RUNNING
                and activity.stage == ActivityStageName.SERVICE.value
                and activity.activity_code == StaffWorkName.GUEST_ROOM_CLEANING.value):
            continue
        activity.status = Activity.Status.CANCELLED
        activity.open_token = None
        activity.save(update_fields=["status", "open_token"])
        WorldEvent.objects.create(
            run=run,
            person=activity.person,
            activity_pk=activity.pk,
            sequence=next_event_sequence(run),
            simulation_time=at,
            kind=ActivityEventName.CANCELLED.value,
            actors=[activity.person.code],
            location=task.target,
            causal_event_sequence=causal.sequence,
            payload={"activity_id": str(activity.pk), "reason": activity_reason},
        )
    task.status = StaffTask.Status.EXPIRED
    task.owner = task.offered_by = task.offered_to = None
    task.offer_expires_at = task.review_at = None
    task.review_decision = None
    task.save(update_fields=["status", "owner", "offered_by", "offered_to",
                             "offer_expires_at", "review_at", "review_decision"])
    return causal
