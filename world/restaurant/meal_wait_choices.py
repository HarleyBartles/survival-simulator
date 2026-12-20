"""Application-time validation for restaurant meal waiting choices."""

from world.codex import (ActivityName, ActivityWaitReasonName, PRESSURE_DEFINITIONS,
                         PressureName, TraitName)
from world.decision import DecisionError
from world.models import Activity, Location, Person
from world.pressures import pressure_decimal


def validate_pre_service_meal_wait(
    *, run, person, selected, graph, run_schedule_for,
    next_meal_opening_after, meal_window_at, route_between,
):
    """Revalidate a scheduled wait without owning generic activity persistence."""
    schedule = run_schedule_for(run)
    opening = next_meal_opening_after(run.simulation_time, schedule.meal_windows)
    restaurant = Location.objects.filter(run=run, code="restaurant").first()
    deferral = person.pressure_deferrals.get(PressureName.HUNGER.value)
    deferral_review_at = (deferral.get("review_at") if isinstance(deferral, dict)
                          else getattr(deferral, "review_at", None))
    if (person.role != Person.Role.GUEST
            or pressure_decimal(person.hunger)
            < pressure_decimal(PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at)
            or (deferral_review_at is not None and deferral_review_at > run.simulation_time)
            or schedule.pre_service_meal_wait_lead_seconds == 0
            or opening is None
            or (selected.opening_at, selected.service_window) != opening
            or selected.opening_at - run.simulation_time
            > schedule.pre_service_meal_wait_lead_seconds
            or meal_window_at(run.simulation_time, schedule.meal_windows) is not None
            or restaurant is None or selected.target_location_id != restaurant.code
            or selected.service_location_code != restaurant.code
            or ActivityName.EAT.value not in restaurant.activities
            or person.location_id is None
            or restaurant.code not in person.known_location_codes
            or Person.Role.GUEST not in (restaurant.access_roles or [Person.Role.GUEST, Person.Role.STAFF])
            or route_between(graph, person.location.code, restaurant.code) is None):
        raise DecisionError("stale_pre_service_meal_wait",
                            "The scheduled opening or restaurant route is no longer eligible")


def validate_meal_seat_wait(*, run, person, packet, selected, meal_seat_wait_seconds):
    """Validate the owner's current seat request within the caller's Run transaction."""
    activity = Activity.objects.select_for_update().filter(
        run=run, person=person, pk=selected.activity_id,
        status=Activity.Status.WAITING_RESOURCE,
        wait_reason=ActivityWaitReasonName.SEATING.value,
        open_token=person.code,
    ).first()
    context = packet.meal_seat_wait
    if (activity is None or context is None
            or context.activity_id != str(activity.pk)
            or selected.deadline_at != context.deadline_at
            or selected.people_ahead != context.people_ahead
            or activity.resource_requested_at != context.requested_at
            or context.deadline_at != context.requested_at + meal_seat_wait_seconds(
                person.traits[TraitName.PATIENCE.value], context.policy)):
        raise DecisionError("stale_meal_seat_wait", "The frozen seat wait is no longer active")
    return {"meal_seat_wait_action": selected.action, "activity_id": str(activity.pk)}
