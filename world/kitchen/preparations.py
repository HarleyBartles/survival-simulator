"""Kitchen-owned persistence for accepted meal preparation work."""

from django.db.models import Max

from world.codex import (
    ActivityEventName,
    MealPreparationStatusName,
    MealRequestStatusName,
    MealServiceEventName,
    StaffWorkEventName,
    StaffWorkName,
    STAFF_WORK_DEFINITIONS,
)
from world.decision import DecisionError
from world.models import (
    Activity,
    MealCookSlot,
    MealPreparation,
    MealRequest,
    StaffTask,
    WorldEvent,
)


def meal_task_start_event(run, task):
    return WorldEvent.objects.filter(
        run=run, kind=MealServiceEventName.PREPARATION_STARTED.value,
        payload__task_id=task.code,
    ).order_by("sequence").first()


def assign_meal_preparations(run, task, source_event, decision=None, task_start_event=None):
    """Fill this accepted cook task's free slots with the oldest unassigned orders."""
    if (task.template_code != StaffWorkName.KITCHEN_PREPARATION.value
            or task.meal_service_location_id is None or task.owner_id is None):
        raise DecisionError("invalid_meal_task", "Meal preparation requires an owned kitchen task and service location")
    if source_event.run_id != run.pk:
        raise DecisionError("invalid_meal_start", "Meal preparation cause must belong to the active run")
    slots = list(MealCookSlot.objects.select_for_update().filter(
        run=run, cook_id=task.owner_id, slot_number__lte=run.meal_slot_capacity,
        current_preparation__isnull=True,
    ).order_by("slot_number")[:run.meal_slot_capacity])
    task_start_event = task_start_event or meal_task_start_event(run, task)
    occurrence_filter = ({
        "service_window": task.meal_service_window,
        "occurrence_open_at": task.meal_window_open_at,
        "occurrence_close_at": task.meal_window_close_at,
    } if task.meal_service_window else {})
    pending_requests = MealRequest.objects.select_for_update().filter(
        run=run, service_location_id=task.meal_service_location_id,
        status=MealRequestStatusName.PENDING.value, **occurrence_filter,
    )
    if task_start_event is not None:
        pending_requests = pending_requests.filter(
            causal_event__sequence__lt=task_start_event.sequence,
        )
    available_preparations = list(MealPreparation.objects.select_for_update().filter(
        run=run, status=MealPreparationStatusName.PREPARING.value,
        active_request__isnull=False, occupied_slot__isnull=True,
        request__service_location_id=task.meal_service_location_id,
        **({f"request__{key}": value for key, value in occurrence_filter.items()}),
    ).select_related("request").order_by("sequence", "id")[:len(slots)])
    requests = list(pending_requests.order_by("sequence", "id")[:max(0, len(slots) - len(available_preparations))])
    if not requests and not available_preparations:
        return 0
    next_preparation_sequence = (run.meal_preparations.aggregate(value=Max("sequence"))["value"] or 0) + 1
    next_event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
    assigned = 0
    for slot, preparation in zip(slots, available_preparations, strict=False):
        assignment_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            actors=sorted({task.owner.code, preparation.request.person.code}),
            location=task.target, causal_event_sequence=preparation.causal_event.sequence,
            causal_decision=decision or task.causal_decision,
            payload={"request_id": preparation.request_id, "preparation_id": preparation.code,
                     "task_id": task.code, "cook_person_id": task.owner.code,
                     "slot_number": slot.slot_number, "takeover": True,
                     "due_at": preparation.due_at},
        )
        preparation.task = task
        preparation.slot = slot
        preparation.causal_event = assignment_event
        preparation.save(update_fields=["task", "slot", "causal_event"])
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        assigned += 1
        next_event_sequence += 1
    for slot, request in zip(slots[assigned:], requests, strict=False):
        assignment_event = WorldEvent.objects.create(
            run=run, sequence=next_event_sequence, simulation_time=run.simulation_time,
            kind=MealServiceEventName.ORDER_ASSIGNED.value,
            actors=sorted({task.owner.code, request.person.code}),
            location=task.target, causal_event_sequence=request.causal_event.sequence,
            causal_decision=decision or task.causal_decision,
            payload={"request_id": request.pk, "task_id": task.code,
                     "cook_person_id": task.owner.code, "slot_number": slot.slot_number,
                     "preparation_seconds": run.meal_preparation_seconds,
                     "service_location_id": request.service_location.code},
        )
        preparation = MealPreparation.objects.create(
            run=run, code=f"meal-preparation:{next_preparation_sequence:06}",
            sequence=next_preparation_sequence, request=request, task=task, slot=slot,
            active_request=request,
            status=MealPreparationStatusName.PREPARING.value,
            started_at=run.simulation_time,
            due_at=run.simulation_time + run.meal_preparation_seconds,
            duration_seconds=run.meal_preparation_seconds,
            remaining_seconds=run.meal_preparation_seconds,
            causal_event=assignment_event,
        )
        slot.current_preparation = preparation
        slot.save(update_fields=["current_preparation"])
        request.status = MealRequestStatusName.PREPARING.value
        request.save(update_fields=["status"])
        next_preparation_sequence += 1
        next_event_sequence += 1
        assigned += 1
    return assigned


def apply_meal_preparation_started(run, task, source_event):
    if task.template_code != StaffWorkName.KITCHEN_PREPARATION.value:
        return 0
    if (source_event.run_id != run.pk
            or source_event.kind != MealServiceEventName.PREPARATION_STARTED.value
            or source_event.payload.get("task_id") != task.code):
        raise DecisionError("invalid_meal_start", "Cook work must start its linked meal preparation")
    task_start_event = meal_task_start_event(run, task)
    return assign_meal_preparations(
        run, task, source_event, task.causal_decision, task_start_event,
    )


def persist_meal_preparation_results(run, result, tasks, persisted_events):
    """Persist engine outcomes and refill slots, returning ready orders by task."""
    preparations = {item.code: item for item in MealPreparation.objects.select_for_update().filter(
        run=run,
    ).select_related("request__person", "request__service_location", "slot__cook", "task")}
    pause_task_codes = {item["task_id"] for item in result["events"]
                        if item["kind"] == StaffWorkEventName.PAUSED.value}
    ready_by_task = {}
    for item in result.get("meal_preparations", []):
        preparation = preparations.get(item["id"])
        if preparation is None:
            raise DecisionError("unknown_meal_preparation", "A completed order has no persisted preparation")
        if item["status"] in (MealPreparationStatusName.COMPLETE.value,
                               MealPreparationStatusName.FAILED.value):
            if preparation.status != MealPreparationStatusName.PREPARING.value:
                raise DecisionError("stale_meal_preparation", "A meal preparation completed from a non-active state")
            source_kind = (MealServiceEventName.ORDER_READY.value
                           if item["status"] == MealPreparationStatusName.COMPLETE.value
                           else MealServiceEventName.PREPARATION_BURNT.value)
            source_event = next((event for event in persisted_events.values()
                                 if event.kind == source_kind
                                 and event.payload.get("preparation_id") == preparation.code), None)
            if source_event is None or source_event.simulation_time != result["simulation_time"]:
                raise ValueError("An order completion needs its same-boundary persisted event")
            completed = item["status"] == MealPreparationStatusName.COMPLETE.value
            preparation.status = item["status"]
            preparation.completed_at = item.get("completed_at")
            preparation.due_at = item.get("completed_at", result["simulation_time"])
            preparation.remaining_seconds = 0
            preparation.active_request = None
            preparation.save(update_fields=["status", "completed_at", "due_at", "remaining_seconds",
                                            "active_request"])
            slot = MealCookSlot.objects.select_for_update().filter(
                current_preparation=preparation,
            ).first()
            if slot is not None:
                slot.current_preparation = None
                slot.save(update_fields=["current_preparation"])
            request = preparation.request
            if completed:
                request.status = MealRequestStatusName.READY.value
                request.ready_at = item["completed_at"]
                request.save(update_fields=["status", "ready_at"])
                ready_by_task.setdefault(preparation.task.code, source_event)
            else:
                request.status = MealRequestStatusName.PENDING.value
                request.ready_at = None
                request.save(update_fields=["status", "ready_at"])
        elif preparation.status == MealPreparationStatusName.PREPARING.value:
            preparation.remaining_seconds = item["remaining_seconds"]
            preparation.save(update_fields=["remaining_seconds"])

    for task_code, source_event in sorted(ready_by_task.items()):
        task = tasks[task_code]
        if task.status == StaffTask.Status.CLAIMED and task_code not in pause_task_codes:
            assign_meal_preparations(
                run, task, source_event, task.causal_decision,
                meal_task_start_event(run, task),
            )
    return ready_by_task


def apply_preparation_boundary(run, result, tasks, activities, persisted_events):
    """Persist preparation outcomes and close cooks whose kitchen work is exhausted."""
    ready_by_task = persist_meal_preparation_results(run, result, tasks, persisted_events)
    pause_task_codes = {item["task_id"] for item in result["events"]
                        if item["kind"] == StaffWorkEventName.PAUSED.value}
    completed_cook_codes = set()
    for task_code, source_event in sorted(ready_by_task.items()):
        task = tasks[task_code]
        if task.status != StaffTask.Status.CLAIMED or task_code in pause_task_codes:
            continue
        active_preparations = MealPreparation.objects.filter(
            run=run, task=task,
            status__in=(MealPreparationStatusName.PREPARING.value, MealPreparationStatusName.PAUSED.value),
        ).exists()
        pending_orders = MealRequest.objects.filter(
            run=run, service_location=task.meal_service_location,
            status=MealRequestStatusName.PENDING.value,
        )
        task_start_event = meal_task_start_event(run, task)
        if task_start_event is not None:
            pending_orders = pending_orders.filter(
                causal_event__sequence__lt=task_start_event.sequence,
            )
        pending_orders = pending_orders.exists()
        if active_preparations or pending_orders:
            continue
        activity = next((candidate for candidate in activities.values()
                         if candidate.staff_task_id == task.pk
                         and candidate.status == Activity.Status.RUNNING), None)
        if activity is None:
            raise DecisionError("missing_cook_activity", "An empty cook commitment must have its active work activity")
        cook_person = task.owner
        cook_code = cook_person.code
        completed_cook_codes.add(cook_code)
        activity.status = Activity.Status.COMPLETE
        activity.completed_at = result["simulation_time"]
        activity.due_at = result["simulation_time"]
        activity.remaining_seconds = 0
        activity.open_token = None
        activity.save(update_fields=["status", "completed_at", "due_at", "remaining_seconds", "open_token"])
        task.status = StaffTask.Status.COMPLETE
        task.owner = None
        task.completed_at = result["simulation_time"]
        task.save(update_fields=["status", "owner", "completed_at"])
        event_sequence = (run.events.aggregate(value=Max("sequence"))["value"] or 0) + 1
        completion = WorldEvent.objects.create(
            run=run, person=cook_person, activity_pk=activity.pk,
            sequence=event_sequence, simulation_time=result["simulation_time"],
            kind=StaffWorkEventName.COMPLETED.value, actors=[cook_code],
            location=task.target, causal_event_sequence=source_event.sequence,
            causal_decision=task.causal_decision,
            payload={"activity_id": activity.pk, "task_id": task.code, "task_code": task.template_code,
                     "outcome": STAFF_WORK_DEFINITIONS[StaffWorkName(task.template_code)].completion_outcome},
        )
        activity_event = WorldEvent.objects.create(
            run=run, person=cook_person, activity_pk=activity.pk,
            sequence=event_sequence + 1, simulation_time=result["simulation_time"],
            kind=ActivityEventName.COMPLETED.value, actors=[cook_code],
            location=task.target, causal_event_sequence=completion.sequence,
            causal_decision=task.causal_decision,
            payload={"activity_id": activity.pk, "activity_code": task.template_code,
                     "location_id": task.target.code},
        )
        persisted_events[completion.sequence] = completion
        persisted_events[activity_event.sequence] = activity_event
    return completed_cook_codes
