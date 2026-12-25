"""Durable person-owned travel and wait for a known meal-service opening."""

from django.db import transaction

from world.models import (
    Evidence, Person, Run, V3MealServiceWait, V3RestaurantOrder,
)
from world.v3.events import append_event
from world.v3.meal_schedule import meal_service_wait_deadline
from world.v3.restaurant import _shortest_route


@transaction.atomic
def begin_meal_service_wait(run: Run, person: Person, choice, at: int) -> V3MealServiceWait:
    run = Run.objects.select_for_update().get(pk=run.pk)
    person = Person.objects.select_for_update().select_related("location").get(
        pk=person.pk, run=run,
    )
    opening = meal_service_wait_deadline(run, at)
    knows_schedule = Evidence.objects.filter(
        run=run, owner=person, subject_code="restaurant",
        predicate="meal_service_schedule", learned_at__lte=at,
    ).exists()
    if at != run.simulation_time or opening is None or not knows_schedule:
        raise ValueError("the next known meal service opening is not within one hour")
    if V3MealServiceWait.objects.filter(
            run=run, person=person,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).exists():
        raise ValueError("person already has an active meal service wait")
    if V3RestaurantOrder.objects.filter(
            run=run, person=person,
            status__in=(V3RestaurantOrder.Status.TRAVELLING,
                        V3RestaurantOrder.Status.RETURNING,
                        V3RestaurantOrder.Status.WAIT_CHOICE,
                        V3RestaurantOrder.Status.WAITING,
                        V3RestaurantOrder.Status.SEATED,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.READY,
                        V3RestaurantOrder.Status.EATING),
    ).exists():
        raise ValueError("person already has an active restaurant journey")
    restaurant = run.locations.get(code="restaurant")
    route, travel_seconds = _shortest_route(run, person.location_id, restaurant.pk)
    if route is None:
        raise ValueError("restaurant is not reachable from the person's location")
    arrival = at + travel_seconds
    wait = V3MealServiceWait.objects.create(
        run=run, person=person, choice_request=choice,
        origin_location=person.location, travel_route=route,
        started_at=at, arrival_due_at=arrival, service_open_due_at=opening,
        status=V3MealServiceWait.Status.TRAVELLING,
    )
    append_event(
        run, "v3.restaurant.meal_service_wait_chosen", at=at,
        person_id=person.pk, actors=(person.code,), location_id=person.location_id,
        payload={"wait_id": wait.pk, "choice_request_id": choice.pk,
                 "travel_route": route, "arrival_due_at": arrival,
                 "service_open_due_at": opening},
    )
    return wait


@transaction.atomic
def settle_meal_service_wait(wait_id: int, at: int) -> V3MealServiceWait:
    initial = V3MealServiceWait.objects.select_related("run").get(pk=wait_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    wait = V3MealServiceWait.objects.select_for_update().select_related(
        "person", "origin_location",
    ).get(pk=wait_id, run=run)
    if wait.status == V3MealServiceWait.Status.TRAVELLING:
        if wait.arrival_due_at != at:
            raise ValueError("meal service travel settles only at its persisted arrival")
        wait.person.location_id = run.locations.get(code="restaurant").pk
        wait.person.save(update_fields=["location"])
        append_event(
            run, "v3.restaurant.meal_service_wait_arrived", at=at,
            person_id=wait.person_id, actors=(wait.person.code,),
            location_id=wait.person.location_id,
            payload={"wait_id": wait.pk, "choice_request_id": wait.choice_request_id},
        )
        if at < wait.service_open_due_at:
            wait.status = V3MealServiceWait.Status.WAITING
            wait.save(update_fields=["status"])
            return wait
    elif wait.status == V3MealServiceWait.Status.WAITING:
        if wait.service_open_due_at != at:
            raise ValueError("meal service wait settles only at its persisted opening")
    else:
        raise ValueError("meal service wait has already completed")
    wait.status = V3MealServiceWait.Status.COMPLETE
    wait.completed_at = at
    wait.save(update_fields=["status", "completed_at"])
    append_event(
        run, "v3.restaurant.meal_service_wait_completed", at=at,
        person_id=wait.person_id, actors=(wait.person.code,),
        location_id=wait.person.location_id,
        payload={"wait_id": wait.pk, "choice_request_id": wait.choice_request_id,
                 "service_open_due_at": wait.service_open_due_at},
    )
    return wait


def meal_service_wait_timers(run: Run) -> dict[int, int]:
    timers = {}
    for wait_id, status, arrival_due_at, opening_at in V3MealServiceWait.objects.filter(
            run=run,
            status__in=(V3MealServiceWait.Status.TRAVELLING,
                        V3MealServiceWait.Status.WAITING),
    ).values_list("pk", "status", "arrival_due_at", "service_open_due_at"):
        due_at = arrival_due_at if status == V3MealServiceWait.Status.TRAVELLING else opening_at
        if due_at is None:
            raise ValueError("active meal service wait has no durable deadline")
        timers[wait_id] = due_at
    return timers
