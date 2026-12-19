"""Persistence for kitchen work opportunities backed by pending meal demand."""

from django.db.models import Count, Max, Min

from world.activity_status import OPEN_ACTIVITY_STATUSES
from world.codex import (
    MealRequestStatusName,
    StaffDutyStateName,
    StaffWorkEventName,
    StaffWorkName,
    STAFF_WORK_DEFINITIONS,
    activity_is_interruptible,
    staff_duty_context,
)
from world.models import Activity, Location, MealCookSlot, MealRequest, Person, StaffTask, WorldEvent
from world.movement import route_between


def ensure_meal_work(run, *, adjacency_for, schedule_for, meal_task_start_event):
    """Create bounded cook task opportunities for pending, unassigned meal demand."""
    break_windows = schedule_for(run).staff_breaks
    definition = STAFF_WORK_DEFINITIONS[StaffWorkName.KITCHEN_PREPARATION]
    all_qualified = list(run.people.select_related("supervisor", "location").filter(
        role=Person.Role.STAFF, job_code__in=[job.value for job in definition.eligible_jobs],
    ).order_by("code"))
    occupied = set(StaffTask.objects.filter(
        run=run, owner__isnull=False,
        status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
    ).values_list("owner_id", flat=True))
    active_personal_activities = Activity.objects.filter(
        run=run, person__role=Person.Role.STAFF, status__in=OPEN_ACTIVITY_STATUSES,
    ).exclude(staff_task__isnull=False).only("person_id", "activity_code", "status", "wait_reason")
    for activity in active_personal_activities:
        try:
            can_interrupt = activity_is_interruptible(activity.activity_code, activity.status,
                                                       activity.wait_reason)
        except (KeyError, ValueError):
            can_interrupt = False
        if not can_interrupt:
            occupied.add(activity.person_id)
    next_task_sequence = run.staff_tasks.count() + 1
    next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    graph = adjacency_for(run)
    newly_affected = set()
    demand_by_location = list(MealRequest.objects.filter(
        run=run, status=MealRequestStatusName.PENDING.value,
    ).values("service_location_id", "service_window", "occurrence_open_at", "occurrence_close_at").annotate(
        outstanding=Count("id"), oldest=Min("requested_at"),
    ).order_by("service_location_id", "occurrence_open_at", "service_window"))
    if not demand_by_location:
        return set()
    task_target = Location.objects.get(run=run, code=definition.location_code)
    for demand in demand_by_location:
        occurrence_open_at = demand["occurrence_open_at"]
        free_cooks = [person for person in all_qualified if person.pk not in occupied
                      and person.staff_schedule_code and (
                          staff_duty_context(person.staff_schedule_code, run.simulation_time,
                                             break_windows)[1] == StaffDutyStateName.ON_SHIFT
                          or (occurrence_open_at is not None
                              and staff_duty_context(person.staff_schedule_code,
                                                     occurrence_open_at,
                                                     break_windows)[1]
                              == StaffDutyStateName.ON_SHIFT)
                      )]
        if not free_cooks:
            continue
        service_location = Location.objects.get(pk=demand["service_location_id"])
        occurrence_filter = {
            "service_window": demand["service_window"],
            "occurrence_open_at": demand["occurrence_open_at"],
            "occurrence_close_at": demand["occurrence_close_at"],
        }
        available_tasks = list(StaffTask.objects.filter(
            run=run, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=service_location,
            meal_service_window=demand["service_window"],
            meal_window_open_at=demand["occurrence_open_at"],
            meal_window_close_at=demand["occurrence_close_at"],
            status__in=(StaffTask.Status.SCHEDULED, StaffTask.Status.AVAILABLE,
                        StaffTask.Status.OFFERED),
        ).order_by("code"))
        slots = max(0, len(free_cooks) - len(available_tasks))
        if slots == 0:
            continue
        claimed_tasks = list(StaffTask.objects.filter(
            run=run, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
            meal_service_location=service_location, owner__isnull=False,
            meal_service_window=demand["service_window"],
            meal_window_open_at=demand["occurrence_open_at"],
            meal_window_close_at=demand["occurrence_close_at"],
            status__in=(StaffTask.Status.CLAIMED, StaffTask.Status.PAUSED),
        ).select_related("owner").order_by("code"))
        pending_requests = list(MealRequest.objects.filter(
            run=run, service_location=service_location,
            **occurrence_filter,
            status=MealRequestStatusName.PENDING.value,
        ).select_related("causal_event").order_by("sequence", "id"))
        covered_request_ids = {
            request.pk for request in pending_requests[:len(available_tasks) * run.meal_slot_capacity]
        }
        for claimed_task in claimed_tasks:
            free_slots = MealCookSlot.objects.filter(
                run=run, cook_id=claimed_task.owner_id,
                slot_number__lte=run.meal_slot_capacity,
                current_preparation__isnull=True,
            ).count()
            start_event = meal_task_start_event(run, claimed_task)
            eligible_pending = [request for request in pending_requests
                                if request.pk not in covered_request_ids
                                and (start_event is None
                                     or request.causal_event.sequence < start_event.sequence)]
            covered_request_ids.update(request.pk for request in eligible_pending[:free_slots])
        uncovered_orders = max(0, len(pending_requests) - len(covered_request_ids))
        needed_tasks = ((uncovered_orders + run.meal_slot_capacity - 1)
                        // run.meal_slot_capacity)
        for _ in range(min(slots, needed_tasks)):
            task_code = f"{StaffWorkName.KITCHEN_PREPARATION.value}:{next_task_sequence:06}"
            now = run.simulation_time
            actors = set()
            for cook in free_cooks:
                actors.add(cook.code)
                if (cook.supervisor_id and cook.supervisor.staff_schedule_code
                        and staff_duty_context(cook.supervisor.staff_schedule_code, now, break_windows)[1]
                        != StaffDutyStateName.OFF_SHIFT):
                    actors.add(cook.supervisor.code)
            for cook in all_qualified:
                if (cook.staff_schedule_code
                        and staff_duty_context(cook.staff_schedule_code, now, break_windows)[1]
                        == StaffDutyStateName.OFF_SHIFT
                        and task_target.code in cook.known_location_codes
                        and Person.Role.STAFF in (task_target.access_roles or
                                                  [Person.Role.GUEST, Person.Role.STAFF])
                        and route_between(graph, cook.location.code, task_target.code) is not None):
                    actors.add(cook.code)
            available_event = WorldEvent.objects.create(
                run=run, sequence=next_event_sequence, simulation_time=now,
                kind=StaffWorkEventName.AVAILABLE.value, actors=sorted(actors),
                location=task_target,
                causal_event_sequence=MealRequest.objects.filter(
                    run=run, service_location=service_location,
                    status=MealRequestStatusName.PENDING.value,
                ).order_by("sequence", "id").values_list("causal_event__sequence", flat=True).first(),
                payload={"task_id": task_code,
                         "task_code": StaffWorkName.KITCHEN_PREPARATION.value,
                         "meal_service_location_id": service_location.code,
                         "meal_service_window": demand["service_window"],
                         "meal_window_open_at": demand["occurrence_open_at"],
                         "meal_window_close_at": demand["occurrence_close_at"],
                         "pending_orders": demand["outstanding"],
                         "oldest_wait_seconds": max(0, now - demand["oldest"]),
                         "available_at": now},
            )
            StaffTask.objects.create(
                run=run, code=task_code, template_code=StaffWorkName.KITCHEN_PREPARATION.value,
                status=StaffTask.Status.AVAILABLE,
                target=task_target, meal_service_location=service_location,
                meal_service_window=demand["service_window"],
                meal_window_open_at=demand["occurrence_open_at"],
                meal_window_close_at=demand["occurrence_close_at"],
                available_at=now, expires_at=max(now + definition.demand_expiry_seconds,
                                                  demand["occurrence_close_at"] or now),
                causal_event=available_event,
            )
            next_event_sequence += 1
            newly_affected.update(actors)
            next_task_sequence += 1
            slots -= 1
    return newly_affected
