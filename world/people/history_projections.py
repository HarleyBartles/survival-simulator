"""Compose the history fields included in a person-detail projection."""

from world.history.person_history import (
    _person_detail_history_projection,
    person_meal_history_projection,
)
from world.housekeeping.visit_projections import (
    _room_visit_occupant_payload,
    _room_visit_requester_payload,
)
from world.reception.projections import reception_service_history_for_person
from world.restaurant.projections import meal_seat_wait_for_person


def person_detail_history_fields(run, person, *, bounded_history=False):
    """Return the inserted history fields and trailing timeline projection separately."""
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

    history_projection = _person_detail_history_projection(
        run=run,
        person=person,
        bounded_history=bounded_history,
    )
    fields = {
        "meal_history": person_meal_history_projection(person),
        "meal_seat_wait": meal_seat_wait_for_person(run, person),
        "reception_service_history": reception_service_history_for_person(run, person),
        "room_visits": room_visit_history,
    }
    return fields, history_projection
