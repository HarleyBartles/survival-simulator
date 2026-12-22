"""V3 actor command handling for one Run owner."""

from world.decision import DecisionError
from world.models import Person, Run, V3ChoiceRequest, V3HousekeepingVisit, V3RestaurantOrder
from world.v3.persistence import commit_preparation_boundary
from world.v3.restaurant_runtime import restore_restaurant_timers
from world.v3.runtime import RunIdentity, RunRuntime
from world.v3.choices import (
    apply_cook_choice, apply_guest_choice, freeze_cook_choice, freeze_guest_choice,
    apply_housekeeper_choice, freeze_housekeeper_choice, resolve_frozen_choice,
)
from world.v3.hotel import cook_is_available
from world.v3.housekeeping import sync_housekeeping_timers
from world.run_runtime_commands import assert_run_lease_locked, complete_run_command_locked
from django.db import transaction


def advance_one(run: Run, *, runtime: RunRuntime | None, owner_id, fencing_generation,
                command_id: int):
    """Advance one v3 Run to its next durable preparation boundary."""
    if runtime is None or runtime.invalidated or runtime.identity.revision != run.revision:
        runtime = RunRuntime(
            RunIdentity(run.pk, run.revision, str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, run)
    sync_housekeeping_timers(runtime, run)
    next_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at__gte=run.simulation_time,
    ).order_by("preparation_due_at", "arrival_order").values_list(
        "preparation_due_at", flat=True,
    ).first()
    arrival_due = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.TRAVELLING,
        arrival_due_at__gte=run.simulation_time,
    ).order_by("arrival_due_at", "arrival_order").values_list("arrival_due_at", flat=True).first()
    if arrival_due is not None:
        next_due = min([due for due in (next_due, arrival_due) if due is not None])
    housekeeping_due = [
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.TRAVELLING,
        ).order_by("arrived_at").values_list("arrived_at", flat=True).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.ACCESS_PENDING,
        ).order_by("access_deadline_at").values_list("access_deadline_at", flat=True).first(),
        V3HousekeepingVisit.objects.filter(
            run=run, status=V3HousekeepingVisit.Status.CLEANING,
        ).order_by("cleaning_due_at").values_list("cleaning_due_at", flat=True).first(),
    ]
    housekeeping_due = [due for due in housekeeping_due if due is not None]
    if housekeeping_due:
        next_due = min([due for due in (next_due, *housekeeping_due) if due is not None])
    if next_due is None:
        raise DecisionError("no_v3_timed_work", "The v3 Run has no scheduled preparation boundary")
    runtime.advance_to(next_due)
    attended = V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        preparation_due_at=next_due, cook__location__code="kitchen",
    ).values_list("pk", flat=True)
    result = commit_preparation_boundary(
        run.pk, runtime, next_due, owner_id=owner_id,
        fencing_generation=fencing_generation, command_id=command_id,
        attended_order_ids=attended,
    )
    return runtime, result


def resolve_cook_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                     fencing_generation, command_id: int):
    """Resolve one cook's frozen D1 work choice and deliver its committed timer."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__job_code="cook",
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        cooks = Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code="cook", location__code="kitchen",
        ).select_related("location").order_by("code")
        cook = next((person for person in cooks
                     if cook_is_available(person.staff_schedule_code, run.simulation_time)), None)
        if cook is None:
            raise DecisionError("no_eligible_cook", "There is no on-duty cook in the kitchen")
        choice = freeze_cook_choice(run.pk, cook.pk)
    resolved = (resolve_frozen_choice(choice.pk)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    applied, order, result = apply_cook_choice(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = RunRuntime(
            RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    else:
        try:
            runtime.schedule_order(order.pk, order.preparation_due_at)
            runtime.identity = RunIdentity(
                run.pk, result["revision"], str(owner_id), fencing_generation,
            )
        except Exception:
            runtime.invalidate()
            runtime = RunRuntime(
                RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
                run.simulation_time,
            )
            restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    return runtime, result


def resolve_guest_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                      fencing_generation, command_id: int):
    """Resolve one hungry guest's intention choice and start its travel timer."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__role=Person.Role.GUEST,
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        guests = Person.objects.filter(
            run=run, role=Person.Role.GUEST, location__code__startswith="room-",
        ).select_related("v3_room_assignment", "location").order_by("code")
        from world.codex import PRESSURE_DEFINITIONS, PressureName
        from world.models import V3RestaurantOrder

        guest = next((person for person in guests
                      if person.location_id == person.v3_room_assignment.room_id
                      and person.hunger >= PRESSURE_DEFINITIONS[PressureName.HUNGER].offers_at
                      and not V3RestaurantOrder.objects.filter(
                          run=run, person=person,
                          status__in=(V3RestaurantOrder.Status.TRAVELLING,
                                      V3RestaurantOrder.Status.WAITING,
                                      V3RestaurantOrder.Status.SEATED,
                                      V3RestaurantOrder.Status.PREPARING,
                                      V3RestaurantOrder.Status.READY),
                      ).exists()), None)
        if guest is None:
            return None
        choice = freeze_guest_choice(run.pk, guest.pk)
    resolved = (resolve_frozen_choice(choice.pk)
                if choice.status == V3ChoiceRequest.Status.FROZEN else choice)
    applied, order, result = apply_guest_choice(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = RunRuntime(
            RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
        )
    if order is not None:
        runtime.schedule_order(order.pk, order.arrival_due_at)
    return runtime, result


def resolve_housekeeper_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                            fencing_generation, command_id: int):
    """Resolve an on-shift housekeeper's room choice through D1 and start travel."""
    choice = V3ChoiceRequest.objects.filter(
        run=run, person__job_code="housekeeper",
        status__in=(V3ChoiceRequest.Status.FROZEN, V3ChoiceRequest.Status.ANSWERED),
        source_revision=run.revision,
    ).order_by("created_at", "person__code").first()
    if choice is None:
        from world.v3.housekeeping import housekeeper_is_available

        staff = Person.objects.filter(
            run=run, role=Person.Role.STAFF, job_code="housekeeper",
        ).select_related("location").order_by("code")
        active_owners = set(V3HousekeepingVisit.objects.filter(
            run=run,
            status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                        V3HousekeepingVisit.Status.ACCESS_PENDING,
                        V3HousekeepingVisit.Status.CLEANING),
        ).values_list("housekeeper_id", flat=True))
        housekeeper = next((person for person in staff if person.pk not in active_owners
                            and housekeeper_is_available(person.staff_schedule_code,
                                                         run.simulation_time)), None)
        if housekeeper is None:
            raise DecisionError("no_eligible_housekeeper", "No housekeeper is on shift")
        choice = freeze_housekeeper_choice(run.pk, housekeeper.pk)
    resolved = resolve_frozen_choice(choice.pk) if choice.status == V3ChoiceRequest.Status.FROZEN else choice
    applied, visit, result = apply_housekeeper_choice(
        resolved.pk, owner_id=owner_id, fencing_generation=fencing_generation,
        command_id=command_id,
    )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = RunRuntime(
            RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    else:
        runtime.identity = RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation)
    sync_housekeeping_timers(runtime, Run.objects.get(pk=run.pk))
    return runtime, result


def housekeeping_command_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                             fencing_generation, command_id: int, payload: dict):
    """Commit one housekeeper work choice or occupant access decision."""
    from world.v3.housekeeping import (
        respond_to_visit, sync_housekeeping_timers,
    )

    with transaction.atomic():
        current = Run.objects.select_for_update().get(pk=run.pk)
        assert_run_lease_locked(current.pk, owner_id, fencing_generation)
        visit = respond_to_visit(
            payload["visit_id"], payload["person_id"], payload["response"],
            current.simulation_time,
        )
        detail = {"visit_id": visit.pk, "visit_status": visit.status,
                  "cleaning_due_at": visit.cleaning_due_at}
        current.revision += 1
        current.save(update_fields=["revision"])
        result = {"id": current.pk, "revision": current.revision,
                  "simulation_time": current.simulation_time, **detail}
        complete_run_command_locked(
            current, command_id, owner_id, fencing_generation, result,
        )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = RunRuntime(
            RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
        )
    sync_housekeeping_timers(runtime, Run.objects.get(pk=run.pk))
    return runtime, result


def depart_restaurant_one(run: Run, *, runtime: RunRuntime | None, owner_id,
                          fencing_generation, command_id: int, order_id: int,
                          person_id: int):
    """Return a diner to their assigned room while preparation keeps its timer."""
    from world.v3.restaurant import leave

    with transaction.atomic():
        current = Run.objects.select_for_update().get(pk=run.pk)
        assert_run_lease_locked(current.pk, owner_id, fencing_generation)
        order = V3RestaurantOrder.objects.select_for_update().select_related(
            "person__v3_room_assignment",
        ).get(pk=order_id, run=current, person_id=person_id)
        if (order.status != V3RestaurantOrder.Status.PREPARING
                or order.person.v3_room_assignment.run_id != current.pk):
            raise DecisionError("restaurant_order_unavailable",
                                "Guest has no active preparation or assigned room")
        guest = Person.objects.select_for_update().get(pk=person_id, run=current)
        guest.location_id = order.person.v3_room_assignment.room_id
        guest.save(update_fields=["location"])
        leave(order.pk, current.simulation_time)
        current.revision += 1
        current.save(update_fields=["revision"])
        result = {"id": current.pk, "revision": current.revision,
                  "simulation_time": current.simulation_time,
                  "departed_person_id": guest.pk, "order_id": order.pk,
                  "preparation_due_at": order.preparation_due_at,
                  "table_released": True}
        complete_run_command_locked(
            current, command_id, owner_id, fencing_generation, result,
        )
    if runtime is None or runtime.invalidated or runtime.env.now != run.simulation_time:
        runtime = RunRuntime(
            RunIdentity(run.pk, result["revision"], str(owner_id), fencing_generation),
            run.simulation_time,
        )
        restore_restaurant_timers(runtime, Run.objects.get(pk=run.pk))
    else:
        runtime.identity = RunIdentity(
            run.pk, result["revision"], str(owner_id), fencing_generation,
        )
    return runtime, result
