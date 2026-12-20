"""Compose the history fields included in a person-detail projection."""

from world.history.person_history import (
    _person_detail_history_projection,
    person_meal_history_projection,
)
from world.housekeeping.visit_projections import room_visit_history_for_person
from world.reception.projections import reception_service_history_for_person
from world.restaurant.projections import meal_seat_wait_for_person


def person_detail_history_fields(run, person, *, bounded_history=False):
    """Return the inserted history fields and trailing timeline projection separately."""
    history_projection = _person_detail_history_projection(
        run=run,
        person=person,
        bounded_history=bounded_history,
    )
    fields = {
        "meal_history": person_meal_history_projection(person),
        "meal_seat_wait": meal_seat_wait_for_person(run, person),
        "reception_service_history": reception_service_history_for_person(run, person),
        "room_visits": room_visit_history_for_person(person),
    }
    return fields, history_projection
