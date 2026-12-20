"""Read projections for private room-visit requests and responses."""

from world.codex import RoomVisitEventName, StaffWorkEventName
from world.models import RoomVisitRequest, RoomVisitResponse, WorldEvent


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


def room_visit_projections_for_run(run):
    """Return the Run detail's latest request and pending response per person."""
    requests_by_requester = {}
    for visit in (
        run.room_visit_requests.filter(
            status__in=(
                RoomVisitRequest.Status.PENDING,
                RoomVisitRequest.Status.EXPIRED,
            ),
        )
        .select_related("requester", "target", "causal_event")
        .order_by("requested_at", "id")
    ):
        requests_by_requester[visit.requester_id] = visit

    responses_by_occupant = {}
    for response in (
        RoomVisitResponse.objects.filter(
            request__run=run,
            request__status=RoomVisitRequest.Status.PENDING,
        )
        .select_related("request", "request__target", "request__requester")
        .order_by("request__requested_at", "request_id")
    ):
        responses_by_occupant[response.person_id] = response
    return requests_by_requester, responses_by_occupant


def room_visit_history_for_person(person):
    """Return this person's bounded requester and occupant room-visit history."""
    sent_room_visits = list(
        person.sent_room_visit_requests.select_related(
            "target",
            "requester",
            "causal_event",
        ).order_by("-requested_at", "-id")[:8]
    )
    received_room_visits = list(
        person.room_visit_responses.select_related(
            "request",
            "request__target",
            "request__requester",
        ).order_by("-request__requested_at", "-id")[:8]
    )
    room_visit_history = [
        _room_visit_requester_payload(visit) | {"requested_at": visit.requested_at}
        for visit in sent_room_visits
    ] + [_room_visit_occupant_payload(response) for response in received_room_visits]
    room_visit_history.sort(key=lambda item: (item["requested_at"], item["id"]))
    return room_visit_history
