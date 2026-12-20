"""Read projections for private room-visit requests and responses."""

from world.codex import RoomVisitEventName, StaffWorkEventName
from world.models import WorldEvent


def _room_visit_latest_outcome(visit):
    outcome_kinds = (
        RoomVisitEventName.DEADLINE_REACHED.value,
        RoomVisitEventName.CLEANING_STARTED.value,
        RoomVisitEventName.REFUSED.value,
        RoomVisitEventName.SKIPPED.value,
        RoomVisitEventName.KEY_USED.value,
        RoomVisitEventName.ACCESS_BLOCKED.value,
        StaffWorkEventName.COMPLETED.value,
        StaffWorkEventName.FAILED.value,
    )
    for event in WorldEvent.objects.filter(
            run=visit.run, sequence__gt=visit.causal_event.sequence,
            kind__in=outcome_kinds).order_by("-sequence"):
        payload = event.payload
        if (payload.get("request_id") == visit.code
                or payload.get("room_visit_id") == visit.code
                or str(payload.get("activity_id", "")) == str(visit.activity_id)):
            return {"event_kind": event.kind, "time": event.simulation_time,
                    "outcome": payload.get("outcome") or event.kind}
    return None


def _room_visit_requester_payload(visit):
    return {"role": "requester", "id": visit.code, "status": visit.status,
            "purpose": visit.purpose, "room_id": visit.target.code, "room": visit.target.name,
            "requested_at": visit.requested_at, "deadline_at": visit.deadline_at,
            "latest_outcome": _room_visit_latest_outcome(visit)}


def _room_visit_occupant_payload(response):
    visit = response.request
    return {"role": "occupant", "id": visit.code, "status": visit.status,
            "purpose": visit.purpose, "room_id": visit.target.code, "room": visit.target.name,
            "requester_name": visit.requester.name, "requested_at": visit.requested_at,
            "deadline_at": visit.deadline_at, "response": response.status,
            "responded_at": response.responded_at}
