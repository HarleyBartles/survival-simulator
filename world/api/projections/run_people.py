"""Person rows embedded in the run-detail API projection."""

from world.codex import ActivityStageName, INTENTION_DEFINITIONS, NEED_MODEL_FIELDS
from world.service_domains.room_visit_projections import (
    _room_visit_occupant_payload,
    _room_visit_requester_payload,
)
from world.service_domains.staff_profile_projections import (
    _staff_profile_payload,
    _staff_schedule_projection,
)
from world.staff_work_payloads import _staff_task_payload


def _run_person_projection(
    *,
    run,
    person,
    owned_task,
    staff_task_offers,
    room_visit_response,
    room_visit_request,
):
    activity = person.open_activities[0] if person.open_activities else None
    return {
        "id": person.code,
        "name": person.name,
        "role": person.role,
        "staff_profile": _staff_profile_payload(person),
        "party_code": person.party_code,
        "staff_schedule": _staff_schedule_projection(person, run.simulation_time, run),
        "age": person.age,
        "gender": person.gender,
        "conditions": person.conditions,
        "location_id": person.location.code,
        "location_name": person.location.name,
        "floor": person.location.floor,
        "needs": {
            pressure: float(getattr(person, field))
            for field, pressure in NEED_MODEL_FIELDS.items()
        },
        "traits": person.traits,
        "intention": person.intention or None,
        "intention_label": (
            INTENTION_DEFINITIONS[person.intention].label
            if person.intention
            else None
        ),
        "staff_task": _staff_task_payload(owned_task) if owned_task else None,
        "staff_task_offers": staff_task_offers,
        "room_visit": (
            _room_visit_occupant_payload(room_visit_response)
            if room_visit_response is not None
            else _room_visit_requester_payload(room_visit_request)
            if room_visit_request is not None
            else None
        ),
        "activity": (
            {
                "kind": activity.kind,
                "activity_code": activity.activity_code,
                "staff_task_id": (
                    activity.staff_task.code if activity.staff_task_id else None
                ),
                "status": activity.status,
                "stage": activity.stage,
                "wait_reason": activity.wait_reason,
                "service_window": activity.service_window_code,
                "origin_id": activity.origin.code,
                "target_id": activity.target.code,
                "target": activity.target.name,
                "route": activity.route,
                "route_index": activity.route_index,
                "current_leg": (
                    activity.route[activity.route_index]
                    if activity.stage == ActivityStageName.TRAVEL.value
                    and activity.route_index < len(activity.route)
                    else None
                ),
                "started_at": activity.started_at,
                "due_at": activity.due_at,
                "remaining_seconds": activity.remaining_seconds,
            }
            if activity is not None
            else None
        ),
    }
