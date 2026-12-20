"""Read projections for restaurant service state."""

from world.codex import ActivityWaitReasonName, MealServiceEventName, TraitName, meal_seat_wait_seconds
from world.models import Activity


def meal_seat_wait_for_person(run, person):
    """Return the person's active, event-backed meal seat wait, if present."""
    seat_activity = (
        person.activities.filter(
            status=Activity.Status.WAITING_RESOURCE,
            wait_reason=ActivityWaitReasonName.SEATING.value,
        )
        .order_by("-created_sequence")
        .first()
    )
    if seat_activity is None or seat_activity.resource_requested_at is None:
        return None

    queue_event = (
        run.events.filter(
            kind=MealServiceEventName.SEAT_QUEUE_JOINED.value,
            actors=[person.code],
            payload__activity_id=seat_activity.pk,
        )
        .order_by("-sequence")
        .first()
    )
    if queue_event is None:
        return None

    deadline_at = seat_activity.resource_requested_at + meal_seat_wait_seconds(
        person.traits[TraitName.PATIENCE.value]
    )
    return {
        "activity_id": str(seat_activity.pk),
        "people_ahead": queue_event.payload["people_ahead"],
        "requested_at": seat_activity.resource_requested_at,
        "deadline_at": deadline_at,
        "remaining_seconds": max(0, deadline_at - run.simulation_time),
        "source_event_sequence": queue_event.sequence,
    }
