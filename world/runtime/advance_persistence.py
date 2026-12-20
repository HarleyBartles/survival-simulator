"""SQL projection of the mutable state returned by one RunRuntime boundary."""

from dataclasses import dataclass

from django.db.models import Max

from world.codex import ActivityEventName, StaffWorkOfferStatusName


@dataclass(frozen=True)
class AdvanceSnapshotState:
    """ORM rows and pre-advance evidence needed by event projection."""

    source_simulation_time: int
    source_sequence_cursor: int
    staff_break_windows: dict
    people_by_code: dict
    people_by_id: dict
    locations_by_code: dict
    activities: dict
    activity_states_before_advance: dict
    tasks: dict
    work_offers: dict


def persist_advance_snapshot_state(
    current_run,
    result,
    engine_snapshot,
    *,
    person_model,
    activity_model,
    run_schedule_for,
    pressure_decimal,
    need_model_fields,
):
    """Apply the engine snapshot without changing its caller-owned transaction."""
    source_simulation_time = current_run.simulation_time
    source_sequence_cursor = current_run.events.aggregate(value=Max("sequence"))["value"] or 0
    staff_break_windows = run_schedule_for(current_run).staff_breaks
    current_run.simulation_time = result["simulation_time"]
    current_run.revision += 1
    people_by_code = {
        person.code: person for person in current_run.people.select_related("location")
    }
    people_by_id = {person.pk: person for person in people_by_code.values()}
    locations_by_code = {location.code: location for location in current_run.locations.all()}
    changed_people = []
    for snapshot_person in result["people"]:
        person = people_by_code[snapshot_person["id"]]
        person.location_id = locations_by_code[snapshot_person["location_id"]].id
        person.intention = snapshot_person.get("intention") or ""
        person.pressure_deferrals = snapshot_person.get("pressure_deferrals", {})
        for field, pressure in need_model_fields.items():
            setattr(person, field, pressure_decimal(snapshot_person["needs"][pressure]))
        changed_people.append(person)
    person_model.objects.bulk_update(
        changed_people,
        ["location", "intention", "pressure_deferrals", *need_model_fields.keys()],
    )

    snapshot_activities = {item["id"]: item for item in result["activities"]}
    activity_event_times = {
        item["activity_id"]: item["time"] for item in result.get("events", [])
        if item.get("kind") in (
            ActivityEventName.COMPLETED.value,
            ActivityEventName.INTERRUPTED.value,
            ActivityEventName.FAILED.value,
            ActivityEventName.CANCELLED.value,
        ) and item.get("activity_id") is not None and item.get("time") is not None
    }
    activities = {
        item.id: item
        for item in current_run.activities.filter(pk__in=snapshot_activities).select_related(
            "causal_decision", "target", "staff_task", "reception_inquiry",
        )
    }
    activity_states_before_advance = {
        activity_id: {
            "status": activity.status,
            "stage": activity.stage,
            "wait_reason": activity.wait_reason,
        }
        for activity_id, activity in activities.items()
    }
    for activity_id, item in snapshot_activities.items():
        activity = activities[activity_id]
        activity.status = item["status"]
        activity.stage = item["stage"]
        activity.route_index = item["route_index"]
        activity.departure_recorded_route_index = item.get("departure_recorded_route_index")
        activity.remaining_seconds = item["remaining_seconds"]
        activity.resource_requested_at = item.get("resource_requested_at")
        activity.wait_reason = item.get("wait_reason", "")
        activity.due_at = result["simulation_time"] + item["remaining_seconds"]
        if item["status"] == activity_model.Status.COMPLETE:
            activity.completed_at = activity_event_times.get(activity_id, result["simulation_time"])
            activity.open_token = None
        elif item["status"] == activity_model.Status.INTERRUPTED:
            activity.interrupted_at = activity_event_times.get(activity_id, result["simulation_time"])
            activity.open_token = None
        elif item["status"] == activity_model.Status.FAILED:
            activity.open_token = None
        elif item["status"] == activity_model.Status.CANCELLED:
            activity.open_token = None
    activity_model.objects.bulk_update(
        activities.values(),
        ["status", "stage", "route_index", "departure_recorded_route_index",
         "resource_requested_at", "wait_reason", "remaining_seconds",
         "due_at", "completed_at", "interrupted_at", "open_token"],
    )
    update_fields = ["simulation_time", "revision"]
    if current_run.observation_boundary_pending_at == engine_snapshot["simulation_time"]:
        current_run.observation_boundary_pending_at = None
        update_fields.append("observation_boundary_pending_at")
    current_run.save(update_fields=update_fields)

    snapshot_tasks = {item["id"]: item for item in result.get("staff_tasks", [])}
    tasks = {
        item.code: item for item in current_run.staff_tasks.filter(code__in=snapshot_tasks)
    }
    for task_code, item in snapshot_tasks.items():
        task = tasks[task_code]
        task.status = item["status"]
        task.owner = people_by_code.get(item.get("owner_person_id"))
        task.offered_by = people_by_code.get(item.get("offered_by_person_id"))
        task.offered_to = people_by_code.get(item.get("offered_to_person_id"))
        task.offer_expires_at = item.get("offer_expires_at")
        task.review_at = item.get("review_at")
        task.review_decision_id = item.get("review_decision_id")
        task.completed_at = item.get("completed_at")
    snapshot_work_offers = {item["id"]: item for item in result.get("staff_work_offers", [])}
    work_offers = {
        item.code: item for item in current_run.staff_work_offers.filter(
            code__in=snapshot_work_offers,
        ).select_related("offered_by", "offered_to")
    }
    for offer_code, item in snapshot_work_offers.items():
        offer = work_offers[offer_code]
        offer.status = item["status"]
        if offer.status != StaffWorkOfferStatusName.PENDING.value:
            offer.active_key = None

    return AdvanceSnapshotState(
        source_simulation_time=source_simulation_time,
        source_sequence_cursor=source_sequence_cursor,
        staff_break_windows=staff_break_windows,
        people_by_code=people_by_code,
        people_by_id=people_by_id,
        locations_by_code=locations_by_code,
        activities=activities,
        activity_states_before_advance=activity_states_before_advance,
        tasks=tasks,
        work_offers=work_offers,
    )
