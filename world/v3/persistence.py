"""Durable v3 boundary commit operations."""

from uuid import UUID
from itertools import combinations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.codex import StaffJobName, StaffScheduleName
from world.models import Connection, Location, Person, RestaurantTable, Run, V3GuestRoomAssignment
from world.models import (
    RunCommand,
    V3HousekeepingObligation,
    V3HousekeepingVisit,
    V3RestaurantOrder,
)
from world.run_runtime_commands import (
    RunRuntimeOwnershipError,
    assert_run_lease_locked,
    complete_run_command_locked,
)
from world.v3.boundary import BoundaryOutcome
from world.v3.hotel import COOK_ROTA, HotelSettings, HotelStart, validate_cook_coverage


@transaction.atomic
def create_run(start: HotelStart, settings: HotelSettings) -> Run:
    """Persist a declared v3 start without invoking v2 bootstrap policy."""
    run = Run.objects.create(
        execution_version=Run.ExecutionVersion.V3,
        scenario=start.code,
        v3_configuration={
            "contract": "v3.declared_hotel.v1",
            "start": {
                "start_time": start.start_time,
                "guest_count": start.guest_count,
                "cook_count": start.cook_count,
                "housekeeper_count": start.housekeeper_count,
            },
            "effective_settings": {
                "meal_preparation_seconds": settings.meal_preparation_seconds,
                "room_cleaning_seconds": settings.room_cleaning_seconds,
                "restaurant_tables": settings.restaurant_tables,
                "seed": settings.seed,
            },
        },
        simulation_time=start.start_time,
        seed=settings.seed,
        bootstrap_ruleset="v3.declared_hotel.v1",
    )
    locations = {
        "lobby": Location.objects.create(
            run=run, code="lobby", name="Lobby", x=0, y=0,
            activities=["rest"], capacities={}, access_roles=[], known_to_roles=["guest", "staff"],
        ),
        "restaurant": Location.objects.create(
            run=run, code="restaurant", name="Restaurant", x=100, y=0,
            activities=["eat"], capacities={}, access_roles=[], known_to_roles=["guest", "staff"],
        ),
        "kitchen": Location.objects.create(
            run=run, code="kitchen", name="Kitchen", x=200, y=0,
            activities=["prepare_meal"], capacities={}, access_roles=["staff"], known_to_roles=["staff"],
        ),
        "staffroom": Location.objects.create(
            run=run, code="staffroom", name="Staffroom", x=0, y=100,
            activities=["sleep"], capacities={}, access_roles=["staff"], known_to_roles=["staff"],
        ),
    }
    for index in range(1, start.guest_count + 1):
        code = f"room-{index:03d}"
        locations[code] = Location.objects.create(
            run=run, code=code, name=f"Guest room {index}", x=index * 10, y=200,
            activities=["sleep"], capacities={}, access_roles=["guest", "staff"],
            known_to_roles=["guest", "staff"],
        )
    for origin, destination in combinations(locations.values(), 2):
        Connection.objects.bulk_create([
            Connection(run=run, origin=origin, destination=destination, travel_seconds=60),
            Connection(run=run, origin=destination, destination=origin, travel_seconds=60),
        ])
    manager = Person.objects.create(
        run=run, code="staff-manager", name="Hotel manager", role=Person.Role.STAFF,
        job_code=StaffJobName.HOTEL_MANAGER.value,
        staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
        age=40, gender="unspecified", location=locations["lobby"],
    )
    head_chef = Person.objects.create(
        run=run, code="staff-head-chef", name="Head chef", role=Person.Role.STAFF,
        job_code=StaffJobName.HEAD_CHEF.value,
        staff_schedule_code=StaffScheduleName.DAY_HEAD_CHEF.value,
        supervisor=manager, age=40, gender="unspecified", location=locations["kitchen"],
    )
    for index in range(1, start.guest_count + 1):
        room = locations[f"room-{index:03d}"]
        guest = Person.objects.create(
            run=run, code=f"guest-{index:03d}", name=f"Guest {index}",
            role=Person.Role.GUEST, age=30, gender="unspecified", location=room,
        )
        V3GuestRoomAssignment.objects.create(
            run=run, person=guest, room=room, assigned_at=start.start_time,
        )
        V3HousekeepingObligation.objects.create(
            run=run, room=room, due_at=start.start_time,
        )
    for index in range(1, start.housekeeper_count + 1):
        Person.objects.create(
            run=run, code=f"housekeeper-{index:03d}", name=f"Housekeeper {index}",
            role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
            staff_schedule_code=StaffScheduleName.DAY_HOUSEKEEPER.value,
            supervisor=manager, age=30, gender="unspecified", location=locations["staffroom"],
        )
    cook_schedules = list(COOK_ROTA)
    assigned_cook_schedules = [
        cook_schedules[(index - 1) % len(cook_schedules)]
        for index in range(1, start.cook_count + 1)
    ]
    validate_cook_coverage(assigned_cook_schedules)
    for index in range(1, start.cook_count + 1):
        schedule = assigned_cook_schedules[index - 1]
        Person.objects.create(
            run=run, code=f"cook-{index:03d}", name=f"Cook {index}",
            role=Person.Role.STAFF, job_code=StaffJobName.COOK.value,
            staff_schedule_code=schedule.value,
            supervisor=head_chef, age=30, gender="unspecified", location=locations["kitchen"],
        )
    for index in range(1, settings.restaurant_tables + 1):
        RestaurantTable.objects.create(run=run, code=f"table-{index:02d}", seat_capacity=2)
    return run


def commit_boundary(run_id: int, outcome: BoundaryOutcome, *, owner_id: UUID,
                    fencing_generation: int, command_id: int) -> dict:
    """Commit the v3 clock and receipt under the current Run fence.

    Callers must have completed speculative SimPy work before entering this
    transaction. A failed commit makes the caller's runtime disposable.
    """
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        assert_run_lease_locked(run_id, owner_id, fencing_generation)
        if run.execution_version != Run.ExecutionVersion.V3:
            raise ValueError("v3 boundary cannot mutate a v2 Run")
        if run.revision != outcome.source_revision:
            raise RunRuntimeOwnershipError("Run changed since the v3 boundary was prepared")
        if outcome.simulation_time < run.simulation_time:
            raise ValueError("v3 boundary cannot move simulation time backwards")
        run.simulation_time = outcome.simulation_time
        run.revision += 1
        run.save(update_fields=["simulation_time", "revision"])
        result = {
            "id": run.pk,
            "execution_version": run.execution_version,
            "revision": run.revision,
            "simulation_time": run.simulation_time,
            "boundary": outcome.receipt,
        }
        complete_run_command_locked(
            run, command_id, owner_id, fencing_generation, result, now=timezone.now(),
        )
        return result


def commit_preparation_boundary(run_id: int, runtime, at: int, *, owner_id: UUID,
                                fencing_generation: int, command_id: int,
                                attended_order_ids=()) -> dict:
    """Commit all due kitchen and housekeeping phases under the Run fence."""
    due_ids = runtime.take_due_orders(at)
    due_housekeeping = runtime.take_due_housekeeping(at)
    attended = set(attended_order_ids)
    try:
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=run_id)
            assert_run_lease_locked(run_id, owner_id, fencing_generation)
            if run.execution_version != Run.ExecutionVersion.V3:
                raise ValueError("v3 boundary cannot mutate a v2 Run")
            if run.revision != runtime.identity.revision:
                raise RunRuntimeOwnershipError("Run changed since runtime reconstruction")
            if at < run.simulation_time:
                raise ValueError("v3 boundary cannot move simulation time backwards")
            orders = list(V3RestaurantOrder.objects.select_for_update().filter(
                run=run, pk__in=due_ids,
            ).filter(
                Q(status=V3RestaurantOrder.Status.PREPARING, preparation_due_at=at)
                | Q(status=V3RestaurantOrder.Status.TRAVELLING, arrival_due_at=at),
            ).order_by("arrival_order", "person_id"))
            arrived_orders = []
            settled_orders = []
            for order in orders:
                if order.status == V3RestaurantOrder.Status.TRAVELLING:
                    from world.v3.restaurant import arrive_from_travel

                    arrived_orders.append(arrive_from_travel(order.pk, at).pk)
                    continue
                cook_attending = (
                    order.pk in attended and order.cook_id is not None
                    and order.cook.location.code == "kitchen"
                )
                diner_present = order.person.location.code == "restaurant"
                if not cook_attending:
                    order.status = V3RestaurantOrder.Status.BURNED
                    order.meal_outcome = "burned"
                elif diner_present:
                    order.status = V3RestaurantOrder.Status.READY
                    order.meal_outcome = "ready"
                else:
                    order.status = V3RestaurantOrder.Status.DISCARDED
                    order.meal_outcome = "unclaimed"
                order.save(update_fields=["status", "meal_outcome"])
                settled_orders.append(order.pk)
            from world.v3.housekeeping import (
                arrive_at_room,
                complete_cleaning,
                expire_visit_access,
            )

            settled_housekeeping = []
            for visit_id, phase, due_at in due_housekeeping:
                visit_state = V3HousekeepingVisit.objects.filter(pk=visit_id).values_list(
                    "status", flat=True,
                ).first()
                expected_status = {
                    "arrive": V3HousekeepingVisit.Status.TRAVELLING,
                    "expire_access": V3HousekeepingVisit.Status.ACCESS_PENDING,
                    "complete_cleaning": V3HousekeepingVisit.Status.CLEANING,
                }.get(phase)
                if expected_status is None:
                    raise ValueError(f"unsupported housekeeping phase {phase!r}")
                if visit_state != expected_status:
                    continue
                if due_at != at:
                    raise ValueError("active housekeeping work was advanced past its durable due time")
                if phase == "arrive":
                    visit = arrive_at_room(visit_id, at)
                elif phase == "expire_access":
                    visit = expire_visit_access(visit_id, at)
                elif phase == "complete_cleaning":
                    visit = complete_cleaning(visit_id, at)
                settled_housekeeping.append({"visit_id": visit.pk, "phase": phase,
                                             "status": visit.status})
            run.simulation_time = at
            run.revision += 1
            run.save(update_fields=["simulation_time", "revision"])
            result = {
                "id": run.pk,
                "revision": run.revision,
                "simulation_time": at,
                "arrived_orders": arrived_orders,
                "settled_orders": settled_orders,
                "settled_housekeeping": settled_housekeeping,
            }
            complete_run_command_locked(
                run, command_id, owner_id, fencing_generation, result, now=timezone.now(),
            )
        runtime.identity = type(runtime.identity)(
            run_id=run_id, revision=runtime.identity.revision + 1,
            owner_id=runtime.identity.owner_id,
            fencing_generation=runtime.identity.fencing_generation,
        )
        from world.v3.housekeeping import sync_housekeeping_timers

        sync_housekeeping_timers(runtime, run)
        return result
    except Exception:
        runtime.invalidate()
        raise
