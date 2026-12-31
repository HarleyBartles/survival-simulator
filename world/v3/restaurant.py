"""Restaurant order, identifiable table and preparation rules for v3."""

from django.db import transaction
from django.db.models import Max, Q

from world.models import (
    Person, RestaurantTable, Run, V3CookReturnJourney, V3RestaurantOrder,
)
from world.v3.events import append_event


from world.v3.hotel import cook_is_available
from world.v3.routing import shortest_route


class RestaurantRuleError(ValueError):
    pass


def _require_v3(run):
    if run.execution_version != Run.ExecutionVersion.V3:
        raise RestaurantRuleError("restaurant v3 rules require a v3 Run")


def effective_cook_slot_capacity(run: Run) -> int:
    """Return this V3 Run's saved per-cook meal capacity."""
    return int(run.meal_slot_capacity)


def _fill_committed_cook_slots(run: Run, cook: Person, at: int, *,
                               completed_order_ids=()) -> tuple[int, ...]:
    """Fill free slots from FIFO seated demand after an accepted cook commitment."""
    capacity = effective_cook_slot_capacity(run)
    active = V3RestaurantOrder.objects.filter(
        run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
    ).count()
    if active >= capacity or cook.location.code != "kitchen":
        return ()
    if V3CookReturnJourney.objects.filter(
        run=run, active_cook=cook,
        status=V3CookReturnJourney.Status.TRAVELLING,
    ).exists():
        return ()
    anchor = V3RestaurantOrder.objects.filter(
        run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
        accepted_work_choice__isnull=False,
    ).order_by("ordered_at", "arrival_order", "pk").first()
    if anchor is None and completed_order_ids:
        anchor = V3RestaurantOrder.objects.filter(
            run=run, cook=cook, pk__in=tuple(completed_order_ids),
            status__in=(V3RestaurantOrder.Status.READY,
                        V3RestaurantOrder.Status.BURNED,
                        V3RestaurantOrder.Status.DISCARDED),
            accepted_work_choice__isnull=False,
        ).order_by("ordered_at", "arrival_order", "pk").first()
    if anchor is None:
        return ()
    from world.codex import (
        StaffDutyStateName, StaffWorkCommitmentName, staff_duty_context,
    )
    from world.scenarios.manifest import (
        run_supports_manager_directed_work,
        run_supports_off_duty_cook_volunteer,
    )

    commitment = StaffWorkCommitmentName(anchor.accepted_work_commitment)
    _, duty, _ = staff_duty_context(cook.staff_schedule_code, at)
    if commitment == StaffWorkCommitmentName.SHIFT_DUTY:
        if not cook_is_available(cook.staff_schedule_code, at):
            return ()
    elif (not run_supports_off_duty_cook_volunteer(run)
          or (duty != StaffDutyStateName.OFF_SHIFT
              and not (duty == StaffDutyStateName.BREAK_AVAILABLE
                       and run_supports_manager_directed_work(run)))):
        return ()
    from world.v3.choices import cook_work_orders
    active = V3RestaurantOrder.objects.filter(
        run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
    ).count()
    free = capacity - active
    if free <= 0:
        return ()
    started = []
    for order in cook_work_orders(run, cook, commitment)[:free]:
        start_preparation(
            order.pk, cook.pk, at, run.meal_preparation_seconds,
            choice_request_id=anchor.accepted_work_choice_id,
            commitment=commitment, automatic_fill=True,
        )
        started.append(order.pk)
    return tuple(started)


@transaction.atomic
def fill_committed_cook_slots(run: Run, at: int, *, cook_ids=None,
                              completed_order_ids_by_cook=None) -> tuple[int, ...]:
    """Atomically fill free slots for still-committed cooks from real FIFO demand."""
    run = Run.objects.select_for_update().get(pk=run.pk)
    _require_v3(run)
    cooks = Person.objects.filter(
        run=run, role=Person.Role.STAFF, job_code="cook",
    )
    if cook_ids is not None:
        cooks = cooks.filter(pk__in=tuple(sorted(set(cook_ids))))
    started = []
    completed_order_ids_by_cook = completed_order_ids_by_cook or {}
    for cook in cooks.select_related("location").order_by("code"):
        started.extend(_fill_committed_cook_slots(
            run, cook, at,
            completed_order_ids=completed_order_ids_by_cook.get(cook.pk, ()),
        ))
    return tuple(started)


def guest_meal_route(run: Run, guest: Person, *, allow_public: bool = False):
    """Return a guest's usable restaurant route from an allowed current origin."""
    if guest.run_id != run.pk or guest.role != Person.Role.GUEST:
        return None
    assignment = getattr(guest, "v3_room_assignment", None)
    restaurant = run.locations.filter(code="restaurant").first()
    if restaurant is None:
        return None
    current_location = guest.location
    role_can_enter = (
        not current_location.access_roles or "guest" in current_location.access_roles
    )
    allowed_origin = (
        role_can_enter and assignment is not None and guest.location_id == assignment.room_id
    ) or (role_can_enter and guest.location_id == restaurant.pk)
    if not allowed_origin and allow_public:
        location = current_location
        assigned_room = run.v3_guest_room_assignments.filter(room_id=location.pk).exists()
        allowed_origin = (
            not assigned_room
            and not location.access_roles
            and "guest" in location.known_to_roles
        )
    if not allowed_origin:
        return None
    route, travel_seconds = shortest_route(run, guest.location_id, restaurant.pk)
    return (route, travel_seconds) if route is not None else None


@transaction.atomic
def arrive(run_id: int, person_id: int, at: int, patience_seconds: int) -> V3RestaurantOrder:
    run = Run.objects.select_for_update().get(pk=run_id)
    _require_v3(run)
    if patience_seconds <= 0 or at < run.simulation_time:
        raise RestaurantRuleError("arrival time and patience must be valid")
    if not run.people.filter(pk=person_id, run=run).exists():
        raise RestaurantRuleError("diner must belong to the Run")
    sequence = (V3RestaurantOrder.objects.filter(run=run).aggregate(value=Max("arrival_order"))["value"] or 0) + 1
    order = V3RestaurantOrder.objects.create(
        run=run, person_id=person_id, arrival_order=sequence, arrived_at=at,
        patience_deadline=at + patience_seconds,
    )
    table = _first_free_table(run)
    if table is not None:
        order.table = table
        order.status = V3RestaurantOrder.Status.SEATED
        order.seated_at = at
        order.seated_wait_review_at = initial_seated_wait_review_at(run, at)
        order.save(update_fields=["table", "status", "seated_at",
                                  "seated_wait_review_at"])
        fill_committed_cook_slots(run, at)
    return order


@transaction.atomic
def begin_restaurant_journey(run_id: int, person_id: int, at: int,
                             patience_seconds: int, meal_choice: str,
                             choice_request_id: int | None = None) -> V3RestaurantOrder:
    """Persist a diner's chosen route and staff return location before travel."""
    run = Run.objects.select_for_update().get(pk=run_id)
    _require_v3(run)
    person = Person.objects.select_for_update().get(pk=person_id, run=run)
    if at != run.simulation_time:
        raise RestaurantRuleError("restaurant travel must begin at the Run clock")
    if person.role == Person.Role.GUEST:
        from world.scenarios.manifest import run_supports_first_hotel_public_guest_meal_origins

        if run_supports_first_hotel_public_guest_meal_origins(run):
            route_result = guest_meal_route(run, person, allow_public=True)
            if route_result is None:
                raise RestaurantRuleError(
                    "guest meal travel must begin from an accessible, reachable location",
                )
            route, travel_seconds = route_result
        else:
            assignment = person.v3_room_assignment
            restaurant = run.locations.get(code="restaurant")
            if person.location_id not in (assignment.room_id, restaurant.pk):
                raise RestaurantRuleError(
                    "guest meal travel must begin from their room or restaurant",
                )
            route, travel_seconds = shortest_route(run, person.location_id, restaurant.pk)
    elif person.role != Person.Role.STAFF:
        raise RestaurantRuleError("only hotel guests and staff may dine at the restaurant")
    else:
        route, travel_seconds = shortest_route(run, person.location_id,
                                                run.locations.get(code="restaurant").pk)
    if patience_seconds <= 0 or meal_choice != "standard":
        raise RestaurantRuleError("restaurant patience and meal choice must be valid")
    if route is None:
        raise RestaurantRuleError("restaurant is not reachable from the diner's current location")
    arrival_at = at + travel_seconds
    sequence = (V3RestaurantOrder.objects.filter(run=run).aggregate(value=Max("arrival_order"))["value"] or 0) + 1
    order = V3RestaurantOrder.objects.create(
        run=run, person=person,
        return_location=(person.location if person.role == Person.Role.STAFF else None),
        arrival_order=sequence,
        choice_request_id=choice_request_id,
        arrived_at=arrival_at, arrival_due_at=arrival_at, travel_route=route,
        patience_deadline=arrival_at + patience_seconds,
        meal_choice=meal_choice,
        status=V3RestaurantOrder.Status.TRAVELLING,
    )
    append_event(
        run, "v3.restaurant.meal_chosen", at=at, person_id=person.pk,
        actors=(person.code,), location_id=person.location_id,
        payload={"order_id": order.pk, "meal_choice": meal_choice,
                 "travel_route": route, "arrival_due_at": arrival_at,
                 **({"choice_request_id": choice_request_id}
                    if choice_request_id is not None else {})},
    )
    return order


def initial_seated_wait_review_at(run: Run, seated_at: int) -> int | None:
    """Return the new-definition first review, leaving older orders unchanged."""
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle

    return (seated_at + 900
            if run_supports_first_hotel_restaurant_lifecycle(run) else None)


@transaction.atomic
def resolve_seated_meal_wait(order_id: int, at: int, *, action: str,
                             choice_request_id: int, person_id: int) -> V3RestaurantOrder:
    """Apply one diner-owned reconsideration of a seated meal wait."""
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().select_related(
        "person", "person__location", "return_location",
    ).filter(pk=order_id, run=run, person_id=person_id).first()
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle

    if (order is None
            or not run_supports_first_hotel_restaurant_lifecycle(run)
            or at != run.simulation_time
            or order.status not in (V3RestaurantOrder.Status.SEATED,
                                    V3RestaurantOrder.Status.PREPARING)
            or order.person.location.code != "restaurant"
            or order.seated_at is None or order.seated_wait_review_at is None
            or at < order.seated_wait_review_at
            or (order.status == V3RestaurantOrder.Status.PREPARING
                and order.preparation_due_at is not None
                and order.preparation_due_at <= at)):
        raise RestaurantRuleError("seated meal wait review is no longer available")
    if action == "continue_waiting":
        order.seated_wait_choice_request_id = choice_request_id
        order.seated_wait_review_at = at + 900
        order.save(update_fields=("seated_wait_choice_request", "seated_wait_review_at"))
        append_event(
            run, "v3.restaurant.seated_wait_continued", at=at,
            person_id=order.person_id, actors=(order.person.code,),
            location_id=order.person.location_id,
            payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                     "elapsed_wait_seconds": at - order.seated_at,
                     "next_review_at": order.seated_wait_review_at},
        )
        return order
    if action != "leave_without_eating":
        raise RestaurantRuleError("unknown seated meal wait decision")
    target = restaurant_return_location(order)
    route, travel_seconds = shortest_route(run, order.person.location_id, target.pk)
    if route is None:
        raise RestaurantRuleError("diner return location is not reachable from the restaurant")
    order.status = V3RestaurantOrder.Status.RETURNING
    order.meal_outcome = "left_before_meal"
    order.table = None
    order.preparation_due_at = None
    order.arrival_due_at = at + travel_seconds
    order.travel_route = route
    order.seated_wait_choice_request_id = choice_request_id
    order.seated_wait_review_at = None
    order.save(update_fields=("status", "meal_outcome", "table", "preparation_due_at",
                              "arrival_due_at", "travel_route",
                              "seated_wait_choice_request", "seated_wait_review_at"))
    append_event(
        run, "v3.restaurant.seated_wait_left", at=at, person_id=order.person_id,
        actors=(order.person.code,), location_id=order.person.location_id,
        payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                 "elapsed_wait_seconds": at - order.seated_at,
                 "cancelled_preparation": order.cook_id is not None},
    )
    allocate_waiters(run, at)
    return order


@transaction.atomic
def arrive_from_travel(order_id: int, at: int) -> V3RestaurantOrder:
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().select_related("person").get(
        pk=order_id, run=run,
    )
    _require_v3(run)
    if (order.status not in (V3RestaurantOrder.Status.TRAVELLING,
                             V3RestaurantOrder.Status.RETURNING)
            or order.arrival_due_at != at):
        raise RestaurantRuleError("diner travel completes only at its original arrival time")
    if order.status == V3RestaurantOrder.Status.RETURNING:
        target = restaurant_return_location(order)
        order.person.location_id = target.pk
        order.person.save(update_fields=["location"])
        order.status = (V3RestaurantOrder.Status.SERVED
                        if order.meal_outcome == "consumed"
                        else V3RestaurantOrder.Status.LEFT)
        order.arrival_due_at = None
        order.save(update_fields=["status", "arrival_due_at"])
        event_kind = ("v3.restaurant.staff_returned_to_work_location"
                      if order.person.role == Person.Role.STAFF
                      else "v3.restaurant.guest_returned_to_room")
        choice_request_id = (order.consumption_choice_request_id
                             if order.meal_outcome == "consumed"
                             else order.seated_wait_choice_request_id
                             or order.wait_choice_request_id)
        append_event(
            run, event_kind, at=at,
            person_id=order.person_id, actors=(order.person.code,),
            location_id=target.pk,
            payload={"order_id": order.pk,
                     "choice_request_id": choice_request_id},
        )
        return order
    order.person.location_id = order.run.locations.get(code="restaurant").pk
    order.person.save(update_fields=["location"])
    allocate_waiters(run, at)
    table = _first_free_table(run)
    order.status = (V3RestaurantOrder.Status.SEATED if table is not None
                    else V3RestaurantOrder.Status.WAIT_CHOICE)
    order.table = table
    order.arrival_due_at = None
    if table is not None:
        order.seated_at = at
        order.seated_wait_review_at = initial_seated_wait_review_at(run, at)
    order.save(update_fields=["status", "table", "arrival_due_at", "seated_at",
                              "seated_wait_review_at"])
    event_kind = ("v3.restaurant.staff_arrived" if order.person.role == Person.Role.STAFF
                  else "v3.restaurant.guest_arrived")
    append_event(
        run, event_kind, at=at, person_id=order.person_id,
        actors=(order.person.code,), location_id=order.person.location_id,
        payload={"order_id": order.pk, "status": order.status},
    )
    if order.status == V3RestaurantOrder.Status.SEATED:
        append_event(
            run, ("v3.restaurant.staff_seated" if order.person.role == Person.Role.STAFF
                  else "v3.restaurant.guest_seated"), at=at, person_id=order.person_id,
            actors=(order.person.code,), location_id=order.person.location_id,
            payload={"order_id": order.pk, "table_code": table.code},
        )
        fill_committed_cook_slots(run, at)
    return order


@transaction.atomic
def close_unseated_orders_at_service_close(run: Run, at: int) -> tuple[int, ...]:
    """Close unseated definition-5 meal journeys before a closing-time seat allocation."""
    from world.v3.meal_schedule import is_meal_service_close_boundary

    run = Run.objects.select_for_update().get(pk=run.pk)
    if not is_meal_service_close_boundary(run, at):
        return ()
    orders = V3RestaurantOrder.objects.select_for_update().filter(
        run=run,
    ).filter(
        Q(status=V3RestaurantOrder.Status.WAIT_CHOICE)
        | Q(status=V3RestaurantOrder.Status.WAITING)
        | Q(status=V3RestaurantOrder.Status.TRAVELLING, arrival_due_at__gte=at),
    ).select_related("person").order_by("arrival_order", "person_id")
    closed = []
    for order in orders:
        order.table = None
        order.meal_outcome = "service_closed"
        if order.person.location.code == "restaurant":
            target = restaurant_return_location(order)
            route, travel_seconds = shortest_route(run, order.person.location_id, target.pk)
            if route is None:
                raise RestaurantRuleError("closed diner cannot return from the restaurant")
            order.status = V3RestaurantOrder.Status.RETURNING
            order.arrival_due_at = at + travel_seconds
            order.travel_route = route
            order.save(update_fields=(
                "status", "arrival_due_at", "travel_route", "table", "meal_outcome",
            ))
        else:
            order.status = V3RestaurantOrder.Status.LEFT
            order.arrival_due_at = None
            order.save(update_fields=("status", "arrival_due_at", "table", "meal_outcome"))
        append_event(
            run, "v3.restaurant.meal_closed_before_seating", at=at,
            person_id=order.person_id, actors=(order.person.code,),
            location_id=order.person.location_id,
            payload={"order_id": order.pk, "choice_request_id": order.choice_request_id,
                     "closed_at": at},
        )
        closed.append(order.pk)
    return tuple(closed)


@transaction.atomic
def accept_table_wait(order_id: int, at: int, *, patience_seconds: int,
                      choice_request_id: int) -> V3RestaurantOrder:
    """Start or continue an individual FIFO wait only after the diner chooses it."""
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().get(pk=order_id, run=run)
    _require_v3(run)
    if (order.status != V3RestaurantOrder.Status.WAIT_CHOICE
            or at != run.simulation_time or patience_seconds <= 0):
        raise RestaurantRuleError("table wait is no longer available")
    continuing = order.wait_choice_request_id is not None
    from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
    if continuing:
        from world.v3.meal_schedule import meal_service_window_at, next_meal_service_close_after

        if not run_supports_first_hotel_wait_expiry_choice(run):
            raise RestaurantRuleError("table wait continuation is not supported")
        if meal_service_window_at(run, at) is None:
            raise RestaurantRuleError("meal service is closed")
        close_at = next_meal_service_close_after(run, at)
        if close_at is None or at + patience_seconds > close_at:
            raise RestaurantRuleError("table wait continuation exceeds meal service")
        sequence = order.arrival_order
    else:
        sequence = (V3RestaurantOrder.objects.filter(run=run).aggregate(
            value=Max("arrival_order"),
        )["value"] or 0) + 1
        order.arrival_order = sequence
        order.arrived_at = at
    order.patience_deadline = at + patience_seconds
    order.wait_choice_request_id = choice_request_id
    order.status = V3RestaurantOrder.Status.WAITING
    order.save(update_fields=(
        "arrival_order", "arrived_at", "patience_deadline",
        "wait_choice_request", "status",
    ))
    append_event(
        run, "v3.restaurant.wait_accepted", at=at, person_id=order.person_id,
        actors=(order.person.code,), location_id=order.person.location_id,
        payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                 "arrival_order": sequence, "patience_deadline": order.patience_deadline,
                 "continued": continuing},
    )
    return order


@transaction.atomic
def leave_table_decision(order_id: int, at: int, *, choice_request_id: int) -> V3RestaurantOrder:
    """Return a diner to their assigned room after declining a full restaurant queue."""
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().select_related(
        "person", "person__v3_room_assignment",
    ).get(pk=order_id, run=run)
    _require_v3(run)
    if order.status != V3RestaurantOrder.Status.WAIT_CHOICE or at != run.simulation_time:
        raise RestaurantRuleError("restaurant leave choice is no longer available")
    target = restaurant_return_location(order)
    route, travel_seconds = shortest_route(run, order.person.location_id, target.pk)
    if route is None:
        raise RestaurantRuleError("diner return location is not reachable from the restaurant")
    order.status = V3RestaurantOrder.Status.RETURNING
    order.arrival_due_at = at + travel_seconds
    order.travel_route = route
    order.wait_choice_request_id = choice_request_id
    order.save(update_fields=("status", "arrival_due_at", "travel_route", "wait_choice_request"))
    append_event(
        run, ("v3.restaurant.staff_left_queue" if order.person.role == Person.Role.STAFF
              else "v3.restaurant.guest_left_queue"), at=at, person_id=order.person_id,
        actors=(order.person.code,), location_id=order.person.location_id,
        payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                 "travel_route": route, "return_due_at": order.arrival_due_at},
    )
    return order


def _first_free_table(run):
    claimed = V3RestaurantOrder.objects.filter(
        run=run, table__isnull=False,
        status__in=(V3RestaurantOrder.Status.SEATED,
                    V3RestaurantOrder.Status.PREPARING,
                    V3RestaurantOrder.Status.READY,
                    V3RestaurantOrder.Status.EATING),
    ).values_list("table_id", flat=True)
    return RestaurantTable.objects.filter(run=run).exclude(pk__in=claimed).order_by("code").first()


def restaurant_return_location(order):
    if order.person.role == Person.Role.STAFF:
        if order.return_location_id is None:
            raise RestaurantRuleError("staff meal is missing its persisted return location")
        return order.return_location
    return order.person.v3_room_assignment.room


@transaction.atomic
def start_preparation(order_id: int, cook_id: int, at: int, duration: int,
                      choice_request_id: int | None = None,
                      commitment=None, *, automatic_fill: bool = False,
                      acceptance_already_recorded: bool = False) -> V3RestaurantOrder:
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().get(pk=order_id, run=run)
    _require_v3(run)
    if order.status != V3RestaurantOrder.Status.SEATED:
        raise RestaurantRuleError("only a seated diner can start preparation")
    cook = Person.objects.select_for_update().filter(
        pk=cook_id, run=order.run, role=Person.Role.STAFF, job_code="cook",
    ).first()
    from world.codex import StaffDutyStateName, StaffWorkCommitmentName, staff_duty_context

    voluntary = commitment == StaffWorkCommitmentName.VOLUNTARY
    if (cook is None or cook.location.code != "kitchen"):
        raise RestaurantRuleError("an eligible cook must be present in the kitchen")
    if V3RestaurantOrder.objects.filter(
            run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
    ).count() >= effective_cook_slot_capacity(run):
        raise RestaurantRuleError("all of this cook's meal preparation slots are occupied")
    _, duty_state, _ = staff_duty_context(cook.staff_schedule_code, at)
    if voluntary:
        from world.scenarios.manifest import run_supports_off_duty_cook_volunteer
        from world.scenarios.manifest import run_supports_manager_directed_work
        voluntary_break = (duty_state == StaffDutyStateName.BREAK_AVAILABLE
                           and run_supports_manager_directed_work(run))
        if (not run_supports_off_duty_cook_volunteer(run)
                or (duty_state != StaffDutyStateName.OFF_SHIFT and not voluntary_break)):
            raise RestaurantRuleError("voluntary preparation requires a break or off-duty cook in a supporting Run")
    elif not cook_is_available(cook.staff_schedule_code, at):
        raise RestaurantRuleError("an eligible cook must be present in the kitchen")
    if duration <= 0 or at < order.run.simulation_time:
        raise RestaurantRuleError("preparation time and duration must be valid")
    order.status = V3RestaurantOrder.Status.PREPARING
    order.cook = cook
    order.ordered_at = at
    order.preparation_due_at = at + duration
    if choice_request_id is not None:
        from world.codex import StaffWorkCommitmentName
        order.accepted_work_choice_id = choice_request_id
        order.accepted_work_commitment = (
            commitment.value if commitment is not None
            else StaffWorkCommitmentName.SHIFT_DUTY.value
        )
    order.save(update_fields=["status", "cook", "ordered_at", "preparation_due_at",
                              "accepted_work_choice", "accepted_work_commitment"])
    if (choice_request_id is not None and not automatic_fill
            and not acceptance_already_recorded):
        append_event(
            run, "v3.kitchen.work_accepted", at=at, person_id=cook.pk,
            actors=(cook.code, order.person.code), location_id=cook.location_id,
            payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                     "meal_choice_request_id": order.choice_request_id,
                     "meal_choice": order.meal_choice,
                     "commitment": (commitment.value if commitment is not None else
                                    StaffWorkCommitmentName.SHIFT_DUTY.value)},
        )
    append_event(
        run, "v3.kitchen.preparation_started", at=at, person_id=order.person_id,
        actors=(order.person.code, cook.code), location_id=cook.location_id,
        payload={"order_id": order.pk, "cook_code": cook.code,
                 "preparation_due_at": order.preparation_due_at,
                 "meal_choice_request_id": order.choice_request_id,
                 **({"choice_request_id": choice_request_id}
                    if choice_request_id is not None else {}),
                 "assignment": "automatic_fifo_fill" if automatic_fill else "accepted_work"},
    )
    if automatic_fill:
        append_event(
            run, "v3.kitchen.preparation_slot_filled", at=at, person_id=cook.pk,
            actors=(cook.code, order.person.code), location_id=cook.location_id,
            payload={"order_id": order.pk, "source_choice_request_id": choice_request_id,
                     "meal_choice_request_id": order.choice_request_id,
                     "commitment": order.accepted_work_commitment,
                     "arrival_order": order.arrival_order,
                     "capacity": effective_cook_slot_capacity(run)},
        )
    return order


@transaction.atomic
def accept_kitchen_work(order_id: int, cook_id: int, at: int, duration: int,
                        choice_request_id: int, commitment, *,
                        allow_remote_shift_duty: bool = False) -> tuple[V3RestaurantOrder, V3CookReturnJourney | None]:
    """Start local preparation or persist accepted travel back to the kitchen."""
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().select_related(
        "person__location",
    ).get(pk=order_id, run=run)
    _require_v3(run)
    cook = Person.objects.select_for_update().select_related("location").get(
        pk=cook_id, run=run, role=Person.Role.STAFF, job_code="cook",
    )
    if (at != run.simulation_time or order.status != V3RestaurantOrder.Status.SEATED
            or order.person.location.code != "restaurant"
            or V3CookReturnJourney.objects.filter(
                run=run, status=V3CookReturnJourney.Status.TRAVELLING,
                active_cook=cook,
            ).exists()
            or V3RestaurantOrder.objects.filter(
                run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
            ).exists()):
        raise RestaurantRuleError("kitchen demand or cook is no longer available")
    from world.codex import StaffWorkCommitmentName
    commitment = StaffWorkCommitmentName(commitment)
    from world.models import V3ChoiceRequest
    if not V3ChoiceRequest.objects.filter(
        pk=choice_request_id, run=run, person=cook,
    ).exists():
        raise RestaurantRuleError("accepted kitchen work must belong to this cook")
    from world.v3.choices import cook_work_commitment, cook_work_orders
    if (cook_work_commitment(
                run, cook, allow_remote_shift_duty=allow_remote_shift_duty,
            ) != commitment
            or order.pk not in {
                candidate.pk for candidate in cook_work_orders(run, cook, commitment)
            }):
        raise RestaurantRuleError("cook commitment or seated demand is no longer eligible")
    if cook.location.code == "kitchen":
        started = start_preparation(
            order.pk, cook.pk, at, duration,
            choice_request_id=choice_request_id, commitment=commitment,
        )
        fill_committed_cook_slots(run, at, cook_ids=(cook.pk,))
        return started, None
    kitchen = run.locations.filter(code="kitchen").first()
    route, travel_seconds = shortest_route(run, cook.location_id, kitchen.pk)
    if route is None or travel_seconds <= 0:
        raise RestaurantRuleError("cook cannot reach the kitchen from the current location")
    journey = V3CookReturnJourney.objects.create(
        run=run, order=order, cook=cook,
        active_cook=cook, active_order=order,
        choice_id=choice_request_id, commitment=commitment,
        status=V3CookReturnJourney.Status.TRAVELLING, route=route,
        started_at=at, arrival_due_at=at + travel_seconds,
    )
    append_event(
        run, "v3.kitchen.work_accepted", at=at, person_id=cook.pk,
        actors=(cook.code, order.person.code), location_id=cook.location_id,
        payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                 "commitment": commitment.value,
                 "return_journey_id": journey.pk,
                 "arrival_due_at": journey.arrival_due_at},
    )
    append_event(
        run, "v3.kitchen.cook_return_started", at=at,
        person_id=cook.pk, actors=(cook.code,), location_id=cook.location_id,
        payload={"order_id": order.pk, "choice_request_id": choice_request_id,
                 "return_journey_id": journey.pk,
                 "route": route, "arrival_due_at": journey.arrival_due_at},
    )
    return order, journey


@transaction.atomic
def settle_cook_return_journey(run: Run, journey_id: int, at: int) -> V3CookReturnJourney:
    """Revalidate route, demand and accepted commitment before preparation."""
    from world.codex import (
        StaffDutyStateName, StaffJobName, StaffWorkCommitmentName,
        staff_duty_context,
    )
    from world.models import V3CookWorkDeferral
    from world.v3.staff_work_journey import saved_work_route_is_current

    journey = V3CookReturnJourney.objects.select_for_update().select_related(
        "order__person", "cook__location",
    ).get(pk=journey_id, run=run)
    if (journey.status != V3CookReturnJourney.Status.TRAVELLING
            or journey.arrival_due_at != at):
        raise RestaurantRuleError("cook return arrival is not due")
    cook, order = journey.cook, journey.order
    kitchen = run.locations.filter(code="kitchen").first()
    route_valid = saved_work_route_is_current(
        run, cook.location_id, kitchen.pk, saved_route=journey.route,
        started_at=journey.started_at, arrival_at=at,
    )
    if route_valid:
        cook.location = kitchen
        cook.save(update_fields=["location"])
    diner_location_code = Person.objects.filter(pk=order.person_id, run=run).values_list(
        "location__code", flat=True,
    ).get()
    if not route_valid:
        failure_code = "route_changed"
    elif (order.status != V3RestaurantOrder.Status.SEATED
          or diner_location_code != "restaurant"):
        failure_code = "demand_gone"
        if order.status == V3RestaurantOrder.Status.SEATED:
            order.status = V3RestaurantOrder.Status.LEFT
            order.table = None
            order.meal_outcome = "diner_left"
            order.save(update_fields=("status", "table", "meal_outcome"))
    else:
        _, duty, _ = staff_duty_context(cook.staff_schedule_code, at)
        commitment = StaffWorkCommitmentName(journey.commitment)
        cook_qualified = (
            cook.run_id == run.pk
            and cook.role == Person.Role.STAFF
            and cook.job_code == StaffJobName.COOK.value
            and not V3RestaurantOrder.objects.filter(
                run=run, cook=cook, status=V3RestaurantOrder.Status.PREPARING,
            ).exists()
        )
        committed_now = cook_qualified and (
            commitment == StaffWorkCommitmentName.SHIFT_DUTY
            and duty == StaffDutyStateName.ON_SHIFT
        )
        if commitment == StaffWorkCommitmentName.VOLUNTARY:
            from world.scenarios.manifest import (
                run_supports_off_duty_cook_volunteer,
                run_supports_manager_directed_work,
            )
            committed_now = (
                cook_qualified
                and run_supports_off_duty_cook_volunteer(run)
                and (duty == StaffDutyStateName.OFF_SHIFT
                     or duty == StaffDutyStateName.BREAK_AVAILABLE
                     and run_supports_manager_directed_work(run))
                and not V3CookWorkDeferral.objects.filter(order=order, cook=cook).exists()
            )
        from world.v3.choices import cook_work_orders
        available_ids = {
            candidate.pk for candidate in cook_work_orders(
                run, cook, commitment,
                exclude_return_journey_id=journey.pk,
            )
        }
        if not committed_now or order.pk not in available_ids:
            failure_code = "commitment_unavailable"
        else:
            failure_code = ""
    if failure_code:
        task_available = (
            order.status == V3RestaurantOrder.Status.SEATED
            and diner_location_code == "restaurant"
        )
        journey.status = V3CookReturnJourney.Status.UNAVAILABLE
        journey.active_cook = None
        journey.active_order = None
        journey.arrival_due_at = None
        journey.terminal_at = at
        journey.failure_code = failure_code
        journey.save(update_fields=["status", "active_cook", "active_order",
                                    "arrival_due_at", "terminal_at", "failure_code"])
        append_event(
            run, "v3.kitchen.cook_return_unavailable", at=at,
            person_id=cook.pk, actors=(cook.code,), location_id=cook.location_id,
            payload={"order_id": order.pk, "return_journey_id": journey.pk,
                     "choice_request_id": journey.choice_id,
                     "failure_code": failure_code,
                     "task_available": task_available},
        )
        return journey
    journey.status = V3CookReturnJourney.Status.COMPLETE
    journey.active_cook = None
    journey.active_order = None
    journey.arrival_due_at = None
    journey.terminal_at = at
    journey.save(update_fields=["status", "active_cook", "active_order",
                                "arrival_due_at", "terminal_at"])
    start_preparation(
        order.pk, cook.pk, at, run.meal_preparation_seconds,
        choice_request_id=journey.choice_id,
        commitment=StaffWorkCommitmentName(journey.commitment),
        acceptance_already_recorded=True,
    )
    fill_committed_cook_slots(run, at, cook_ids=(cook.pk,))
    append_event(
        run, "v3.kitchen.cook_return_completed", at=at,
        person_id=cook.pk, actors=(cook.code,), location_id=kitchen.pk,
        payload={"order_id": order.pk, "return_journey_id": journey.pk,
                 "choice_request_id": journey.choice_id,
                 "preparation_due_at": order.preparation_due_at},
    )
    return journey


@transaction.atomic
def leave(order_id: int, at: int) -> list[int]:
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().get(pk=order_id, run=run)
    _require_v3(run)
    if order.status == V3RestaurantOrder.Status.PREPARING:
        order.table = None
        order.save(update_fields=["table"])
    elif order.status in (V3RestaurantOrder.Status.WAITING, V3RestaurantOrder.Status.SEATED):
        order.status = V3RestaurantOrder.Status.LEFT
        order.table = None
        order.save(update_fields=["status", "table"])
    else:
        raise RestaurantRuleError("order cannot leave from its current state")
    append_event(
        run, "v3.restaurant.order_left_or_table_released", at=at,
        person_id=order.person_id,
        actors=(order.person.code,), location_id=order.person.location_id,
        payload={"order_id": order.pk, "order_status": order.status,
                 "preparation_due_at": order.preparation_due_at},
    )
    return allocate_waiters(run, at)


@transaction.atomic
def allocate_waiters(run: Run, at: int) -> list[int]:
    """Allocate free tables in arrival order before expiring deadlines at `at`."""
    run = Run.objects.select_for_update().get(pk=run.pk)
    _require_v3(run)
    seated = []
    while (table := _first_free_table(run)) is not None:
        order = V3RestaurantOrder.objects.select_for_update().filter(
            run=run, status=V3RestaurantOrder.Status.WAITING,
            arrived_at__lte=at, patience_deadline__gte=at,
        ).order_by("arrival_order", "person__code", "pk").first()
        if order is None:
            break
        order.table = table
        order.status = V3RestaurantOrder.Status.SEATED
        order.seated_at = at
        order.seated_wait_review_at = initial_seated_wait_review_at(run, at)
        order.save(update_fields=["table", "status", "seated_at",
                                  "seated_wait_review_at"])
        append_event(
            run, ("v3.restaurant.staff_seated" if order.person.role == Person.Role.STAFF
                  else "v3.restaurant.guest_seated"), at=at, person_id=order.person_id,
            actors=(order.person.code,), location_id=order.person.location_id,
            payload={"order_id": order.pk, "table_code": table.code},
        )
        seated.append(order.pk)
    expired = V3RestaurantOrder.objects.select_for_update().select_related(
        "person", "person__v3_room_assignment", "return_location",
    ).filter(
        run=run, status=V3RestaurantOrder.Status.WAITING, patience_deadline__lte=at,
    ).order_by("patience_deadline", "arrival_order", "person_id")
    for order in expired:
        from world.scenarios.manifest import run_supports_first_hotel_wait_expiry_choice
        if run_supports_first_hotel_wait_expiry_choice(run):
            order.status = V3RestaurantOrder.Status.WAIT_CHOICE
            order.arrival_due_at = None
            order.save(update_fields=("status", "arrival_due_at"))
            return_due_at = None
        else:
            target = restaurant_return_location(order)
            route, travel_seconds = shortest_route(run, order.person.location_id, target.pk)
            if route is None:
                raise RestaurantRuleError("diner return location is not reachable from the restaurant")
            order.status = V3RestaurantOrder.Status.RETURNING
            order.arrival_due_at = at + travel_seconds
            order.travel_route = route
            order.save(update_fields=("status", "arrival_due_at", "travel_route"))
            return_due_at = order.arrival_due_at
        payload = {"order_id": order.pk,
                   "choice_request_id": order.wait_choice_request_id,
                   "patience_deadline": order.patience_deadline}
        if return_due_at is not None:
            payload["return_due_at"] = return_due_at
        append_event(
            run, ("v3.restaurant.wait_expired" if order.person.role == Person.Role.GUEST
                  else "v3.restaurant.staff_wait_expired"), at=at, person_id=order.person_id,
            actors=(order.person.code,), location_id=order.person.location_id,
            payload=payload,
        )
    fill_committed_cook_slots(run, at)
    return seated


@transaction.atomic
def settle_preparation(order_id: int, at: int, *, attended: bool) -> V3RestaurantOrder:
    initial = V3RestaurantOrder.objects.select_related("run").get(pk=order_id)
    run = Run.objects.select_for_update().get(pk=initial.run_id)
    order = V3RestaurantOrder.objects.select_for_update().select_related("person__location").get(
        pk=order_id, run=run,
    )
    _require_v3(run)
    if order.status != V3RestaurantOrder.Status.PREPARING or order.preparation_due_at != at:
        raise RestaurantRuleError("preparation may settle only at its original due time")
    diner_present = order.person.location.code == "restaurant"
    if not attended:
        order.status = V3RestaurantOrder.Status.BURNED
        order.meal_outcome = "burned"
    elif diner_present:
        order.status = V3RestaurantOrder.Status.READY
        order.meal_outcome = "ready"
    else:
        order.status = V3RestaurantOrder.Status.DISCARDED
        order.meal_outcome = "unclaimed"
    order.seated_wait_review_at = None
    order.save(update_fields=["status", "meal_outcome", "seated_wait_review_at"])
    append_event(
        run, "v3.kitchen.preparation_settled", at=at, person_id=order.person_id,
        actors=tuple(code for code in (
            order.person.code, order.cook.code if order.cook_id else None,
        ) if code), location_id=order.person.location_id,
        payload={"order_id": order.pk, "outcome": order.meal_outcome,
                 "responsible_cook_code": order.cook.code if order.cook_id else None,
                 "diner_present": diner_present, "cook_attended": attended},
    )
    if order.cook_id is not None:
        fill_committed_cook_slots(
            run, at, cook_ids=(order.cook_id,),
            completed_order_ids_by_cook={order.cook_id: (order.pk,)},
        )
    return order


@transaction.atomic
def continue_prepared_meal(run: Run, order_id: int, at: int) -> V3RestaurantOrder:
    """Begin timed eating from the diner’s already-applied meal choice."""
    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    order = V3RestaurantOrder.objects.select_for_update().select_related(
        "person", "person__location", "choice_request",
    ).get(pk=order_id, run=locked_run)
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    from world.models import V3ChoiceRequest

    if (not run_supports_first_hotel_restaurant_lifecycle(locked_run)
            or order.status != V3RestaurantOrder.Status.READY
            or order.person.location.code != "restaurant"
            or order.choice_request_id is None or at != locked_run.simulation_time
            or order.choice_request.status != V3ChoiceRequest.Status.APPLIED
            or locked_run.meal_eating_seconds <= 0):
        raise RestaurantRuleError("prepared meal cannot continue from its saved meal choice")
    order.status = V3RestaurantOrder.Status.EATING
    order.eating_due_at = at + locked_run.meal_eating_seconds
    order.consumption_choice_request_id = order.choice_request_id
    order.save(update_fields=("status", "eating_due_at", "consumption_choice_request"))
    append_event(
        locked_run, "v3.restaurant.eating_started", at=at,
        person_id=order.person_id, actors=(order.person.code,),
        location_id=order.person.location_id,
        payload={"order_id": order.pk,
                 "choice_request_id": order.choice_request_id,
                 "eating_due_at": order.eating_due_at,
                 "continuation_of_applied_meal_choice": True},
    )
    return order


@transaction.atomic
def continue_ready_meals_without_choice(run: Run) -> tuple[int, ...]:
    """Continue saved meal choices that have no currently due competing action."""
    locked_run = Run.objects.select_for_update().get(pk=run.pk)
    from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
    if not run_supports_first_hotel_restaurant_lifecycle(locked_run):
        return ()
    from world.v3.choices import ready_meal_has_competing_choice

    continued = []
    orders = V3RestaurantOrder.objects.select_related(
        "person", "person__location",
    ).filter(
        run=locked_run, status=V3RestaurantOrder.Status.READY,
        person__location__code="restaurant",
    ).order_by("arrival_order", "person__code")
    for order in orders:
        if not ready_meal_has_competing_choice(locked_run, order):
            started = continue_prepared_meal(locked_run, order.pk, locked_run.simulation_time)
            continued.append(started.pk)
    if continued:
        from world.v3.choices import _advance_decision_state
        locked_run.revision += 1
        _advance_decision_state(locked_run)
        locked_run.save(update_fields=("revision", "decision_state_version"))
    return tuple(continued)


@transaction.atomic
def settle_eating(run: Run, order: V3RestaurantOrder, at: int) -> V3RestaurantOrder:
    """Apply the selected meal once at its persisted Run boundary."""
    run = Run.objects.select_for_update().get(pk=run.pk)
    order = V3RestaurantOrder.objects.select_for_update().select_related(
        "person", "return_location",
    ).get(pk=order.pk, run=run)
    _require_v3(run)
    if (order.status != V3RestaurantOrder.Status.EATING
            or order.eating_due_at != at or order.consumption_choice_request_id is None):
        raise RestaurantRuleError("eating may settle only at its original due time")
    diner = Person.objects.select_for_update().get(pk=order.person_id, run=run)
    apply_completed_meal_effects(run, diner)
    order.meal_outcome = "consumed"
    order.table = None
    order.eating_due_at = None
    order.status = V3RestaurantOrder.Status.SERVED
    if diner.role == Person.Role.STAFF:
        target = restaurant_return_location(order)
        route, travel_seconds = shortest_route(run, diner.location_id, target.pk)
        if route is None:
            raise RestaurantRuleError("staff work location is not reachable from the restaurant")
        order.status = V3RestaurantOrder.Status.RETURNING
        order.arrival_due_at = at + travel_seconds
        order.travel_route = route
    order.save(update_fields=["status", "meal_outcome", "table", "eating_due_at",
                              "arrival_due_at", "travel_route"])
    from world.v3.events import append_event
    append_event(
        run, "v3.restaurant.meal_consumed", at=at, person_id=diner.pk,
        actors=(diner.code,), location_id=diner.location_id,
        payload={"order_id": order.pk, "hunger_after": str(diner.hunger),
                 "choice_request_id": order.consumption_choice_request_id,
                 **({"meal_drink_included": True}
                    if _meal_hydration_enabled(run) else {})},
    )
    from world.v3.choices import clear_active_intention
    clear_active_intention(run, diner, reason="food_eaten",
                           choice_id=order.consumption_choice_request_id, at=at)
    return order


def _meal_hydration_enabled(run: Run) -> bool:
    from world.scenarios.manifest import run_supports_first_hotel_meal_hydration

    return run_supports_first_hotel_meal_hydration(run)


def apply_completed_meal_effects(run: Run, diner: Person) -> None:
    """Apply standard meal effects only inside a consumed-meal transaction."""
    from world.codex import ACTIVITY_DEFINITIONS, ActivityName, PressureName
    from decimal import Decimal

    effect = ACTIVITY_DEFINITIONS[ActivityName.CONSUME_STANDARD_MEAL].effect[PressureName.HUNGER]
    diner.hunger = max(Decimal("0"), diner.hunger + Decimal(str(effect)))
    fields = ["hunger"]
    if _meal_hydration_enabled(run):
        diner.thirst = Decimal("0.000")
        diner.thirst_growth_remainder = 0
        fields.extend(["thirst", "thirst_growth_remainder"])
    diner.save(update_fields=fields)
