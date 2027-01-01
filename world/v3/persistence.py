"""Durable v3 boundary commit operations."""

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID
from itertools import combinations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.codex import PressureName, StaffJobName, StaffScheduleName
from world.models import (
    Connection, Evidence, Location, Person, RestaurantTable, Run, V3GuestRoomAssignment,
)
from world.models import (
    RunCommand,
    V3HousekeepingObligation,
    V3HousekeepingVisit,
    V3RestaurantOrder,
    V3GuestCheckIn,
    V3SleepEpisode,
    V3WaterJourney,
    V3RecreationEpisode,
    V3CookReturnJourney,
    V3ReceptionistReturnJourney,
)
from world.knowledge import EvidenceKind, EvidencePredicate, EvidenceSubjectKind
from world.run_runtime_commands import (
    RunRuntimeOwnershipError,
    assert_run_lease_locked,
    complete_run_command_locked,
)
from world.scenarios.catalog import resolve_scenario
from world.scenarios.manifest import (
    run_supports_first_hotel_hydration, run_supports_first_hotel_guest_tv_recreation,
    run_supports_first_hotel_guest_recreation_growth,
    run_supports_first_hotel_guest_reading,
    run_supports_first_hotel_public_guest_meal_origins,
    run_supports_first_hotel_personal_thirst_profile,
    run_supports_first_hotel_staff_names,
    run_supports_first_hotel_staff_recreation,
    scenario_manifest_for_preset,
    scenario_manifest_payload,
)
from world.v3.boundary import BoundaryOutcome
from world.v3.hotel import COOK_ROTA, HotelSettings, HotelStart, validate_cook_coverage
from world.v3.runtime import RunIdentity, RunRuntime
from world.v3.hunger import (
    effective_hunger, grow_hunger, next_guest_hunger_boundary,
    next_staff_hunger_boundary, profile_for,
)
from world.v3.meal_schedule import resolve_v3_meal_windows
from world.v3.sleep import (
    next_person_fatigue_boundary, profile_for as fatigue_profile_for,
)
from world.v3.thirst import grow_thirst, next_person_thirst_boundary, profile_for as thirst_profile_for
from world.v3.recreation_pressure import (
    next_guest_recreation_boundary, profile_for as recreation_profile_for,
)
from world.v3.guest_names import (
    gender_for as seeded_gender_for, guest_names_for, staff_names_for,
)


@dataclass(frozen=True)
class RuntimeSnapshot:
    """One committed projection used to reconstruct a Run environment."""

    run_id: int
    revision: int
    decision_state_version: int
    simulation_time: int
    restaurant_timers: tuple[tuple[int, int], ...]
    meal_service_wait_timers: tuple[tuple[int, int], ...]
    housekeeping_timers: tuple[tuple[int, str, int], ...]
    hunger_timers: tuple[tuple[int, int], ...]
    fatigue_timers: tuple[tuple[int, int], ...]
    thirst_timers: tuple[tuple[int, int], ...]
    recreation_timers: tuple[tuple[int, int], ...]
    water_timers: tuple[tuple[int, int], ...]
    sleep_timers: tuple[tuple[int, int], ...]


@transaction.atomic
def collect_runtime_snapshot(run_id: int, *, owner_id: UUID,
                             fencing_generation: int) -> RuntimeSnapshot:
    """Collect timer state while holding the Run lock used by every v3 writer.

    The configured MySQL isolation is READ COMMITTED. The Run row lock makes
    these multi-query reads coherent because active v3 writers lock that row
    before changing Run-owned domain or decision state.
    """
    run = Run.objects.select_for_update().get(pk=run_id)
    assert_run_lease_locked(run_id, owner_id, fencing_generation)
    if run.execution_version != Run.ExecutionVersion.V3:
        raise ValueError("runtime snapshots require a v3 Run")
    restaurant_timers = []
    for order_id, status, arrival_due_at, preparation_due_at, eating_due_at, patience_deadline in run.v3_restaurant_orders.filter(
            status__in=(V3RestaurantOrder.Status.TRAVELLING,
                        V3RestaurantOrder.Status.RETURNING,
                        V3RestaurantOrder.Status.WAITING,
                        V3RestaurantOrder.Status.PREPARING,
                        V3RestaurantOrder.Status.EATING),
    ).values_list("pk", "status", "arrival_due_at", "preparation_due_at", "eating_due_at",
                   "patience_deadline"):
        if status in (V3RestaurantOrder.Status.TRAVELLING,
                      V3RestaurantOrder.Status.RETURNING):
            due_at = arrival_due_at
        elif status == V3RestaurantOrder.Status.WAITING:
            due_at = patience_deadline
        elif status == V3RestaurantOrder.Status.EATING:
            due_at = eating_due_at
        else:
            due_at = preparation_due_at
        if due_at is None:
            raise ValueError("active restaurant work is missing its durable deadline")
        restaurant_timers.append((order_id, due_at))
    from world.v3.meal_service_wait import meal_service_wait_timers
    service_wait_timers = meal_service_wait_timers(run)
    active_diner_ids = set(run.v3_restaurant_orders.filter(
        status__in=(V3RestaurantOrder.Status.TRAVELLING,
                    V3RestaurantOrder.Status.RETURNING,
                    V3RestaurantOrder.Status.WAIT_CHOICE,
                    V3RestaurantOrder.Status.WAITING,
                    V3RestaurantOrder.Status.SEATED,
                    V3RestaurantOrder.Status.PREPARING,
                    V3RestaurantOrder.Status.READY,
                    V3RestaurantOrder.Status.EATING),
    ).values_list("person_id", flat=True))
    active_diner_ids.update(run.v3_meal_service_waits.filter(
        status__in=("travelling", "waiting"),
    ).values_list("person_id", flat=True))
    hunger_timers = []
    fatigue_timers = []
    thirst_timers = []
    recreation_timers = []
    active_sleepers = set(run.v3_sleep_episodes.filter(
        status__in=("travelling", "sleeping"),
    ).values_list("person_id", flat=True))
    sleeping_people = set(run.v3_sleep_episodes.filter(
        status=V3SleepEpisode.Status.SLEEPING,
    ).values_list("person_id", flat=True))
    for person in run.people.order_by("code"):
        if (person.pk not in active_diner_ids and person.pk not in active_sleepers
                and person.hunger_growth_per_hour is not None):
            due_at = (next_guest_hunger_boundary(person, run.simulation_time)
                      if person.role == Person.Role.GUEST
                      else next_staff_hunger_boundary(person, run.simulation_time)
                      if person.role == Person.Role.STAFF else None)
            if due_at is not None and due_at > run.simulation_time:
                hunger_timers.append((person.pk, due_at))
        if person.pk not in active_sleepers and person.fatigue_growth_per_hour is not None:
            due_at = next_person_fatigue_boundary(person, run.simulation_time)
            if due_at is not None and due_at > run.simulation_time:
                fatigue_timers.append((person.pk, due_at))
        if person.pk not in active_sleepers and person.thirst_growth_per_hour is not None:
            due_at = next_person_thirst_boundary(person, run.simulation_time)
            if due_at is not None and due_at > run.simulation_time:
                thirst_timers.append((person.pk, due_at))
        if (person.role == Person.Role.GUEST
                and person.recreation_growth_per_hour is not None
                and person.pk not in sleeping_people):
            due_at = next_guest_recreation_boundary(person, run.simulation_time)
            if due_at is not None and due_at > run.simulation_time:
                recreation_timers.append((person.pk, due_at))
    sleep_timers = []
    for episode_id, status, arrival_due_at, wake_due_at in run.v3_sleep_episodes.filter(
            status__in=("travelling", "sleeping"),
    ).values_list("pk", "status", "arrival_due_at", "wake_due_at"):
        due_at = arrival_due_at if status == "travelling" else wake_due_at
        if due_at is None:
            raise ValueError("active sleep episode is missing its durable deadline")
        sleep_timers.append((episode_id, due_at))
    water_timers = []
    for journey_id, status, arrival_due_at, drink_due_at in run.v3_water_journeys.filter(
            status__in=(V3WaterJourney.Status.TRAVELLING,
                        V3WaterJourney.Status.DRINKING),
    ).values_list("pk", "status", "arrival_due_at", "drink_due_at"):
        due_at = arrival_due_at if status == V3WaterJourney.Status.TRAVELLING else drink_due_at
        if due_at is None:
            raise ValueError("active water journey is missing its durable deadline")
        water_timers.append((journey_id, due_at))
    housekeeping_timers = []
    for visit_id, status, arrived_at, access_deadline_at, entry_response_deadline_at, cleaning_due_at, exit_due_at in (
            run.v3_housekeeping_visits.filter(
                status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                            V3HousekeepingVisit.Status.ACCESS_PENDING,
                            V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                            V3HousekeepingVisit.Status.CLEANING,
                            V3HousekeepingVisit.Status.EXITING,
                            V3HousekeepingVisit.Status.DND_EXITING),
            ).values_list("pk", "status", "arrived_at", "access_deadline_at",
                          "entry_response_deadline_at",
                          "cleaning_due_at", "exit_due_at")):
        if status == V3HousekeepingVisit.Status.TRAVELLING:
            phase, due_at = "arrive", arrived_at
        elif status == V3HousekeepingVisit.Status.ACCESS_PENDING:
            phase, due_at = "expire_access", access_deadline_at
        elif status == V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING:
            phase, due_at = "expire_entry_permission", entry_response_deadline_at
        elif status in (V3HousekeepingVisit.Status.EXITING,
                        V3HousekeepingVisit.Status.DND_EXITING):
            phase, due_at = "exit_room", exit_due_at
        else:
            phase, due_at = "complete_cleaning", cleaning_due_at
        if due_at is None:
            raise ValueError("active housekeeping work is missing its durable deadline")
        housekeeping_timers.append((visit_id, phase, due_at))
    return RuntimeSnapshot(
        run_id=run.pk, revision=run.revision,
        decision_state_version=run.decision_state_version,
        simulation_time=run.simulation_time,
        restaurant_timers=tuple(sorted(restaurant_timers)),
        meal_service_wait_timers=tuple(sorted(service_wait_timers.items())),
        housekeeping_timers=tuple(sorted(housekeeping_timers)),
        hunger_timers=tuple(sorted(hunger_timers)),
        fatigue_timers=tuple(sorted(fatigue_timers)),
        thirst_timers=tuple(sorted(thirst_timers)),
        recreation_timers=tuple(sorted(recreation_timers)),
        water_timers=tuple(sorted(water_timers)),
        sleep_timers=tuple(sorted(sleep_timers)),
    )


@transaction.atomic
def runtime_snapshot_is_current(snapshot: RuntimeSnapshot, *, owner_id: UUID,
                                fencing_generation: int) -> bool:
    """Recheck owner and both change tokens before a snapshot is published."""
    run = Run.objects.select_for_update().get(pk=snapshot.run_id)
    assert_run_lease_locked(run.pk, owner_id, fencing_generation)
    return (run.execution_version == Run.ExecutionVersion.V3
            and run.revision == snapshot.revision
            and run.decision_state_version == snapshot.decision_state_version)


def runtime_from_sql_snapshot(run_id: int, *, owner_id: UUID,
                              fencing_generation: int) -> RunRuntime:
    """Build outside SQL locks, then reject any snapshot changed during build."""
    snapshot = collect_runtime_snapshot(
        run_id, owner_id=owner_id, fencing_generation=fencing_generation,
    )
    runtime = RunRuntime(
        RunIdentity(snapshot.run_id, snapshot.revision, str(owner_id),
                    fencing_generation, snapshot.decision_state_version),
        snapshot.simulation_time,
    )
    runtime.replace_order_timers(dict(snapshot.restaurant_timers))
    from world.v3.restaurant_runtime import sync_restaurant_slots
    sync_restaurant_slots(runtime, Run.objects.get(pk=run_id))
    runtime.replace_meal_service_wait_timers(dict(snapshot.meal_service_wait_timers))
    for visit_id, phase, due_at in snapshot.housekeeping_timers:
        runtime.schedule_housekeeping(visit_id, phase, due_at)
    for person_id, due_at in snapshot.hunger_timers:
        runtime.schedule_person_hunger(person_id, due_at)
    for person_id, due_at in snapshot.fatigue_timers:
        runtime.schedule_person_fatigue(person_id, due_at)
    for person_id, due_at in snapshot.thirst_timers:
        runtime.schedule_person_thirst(person_id, due_at)
    for person_id, due_at in snapshot.recreation_timers:
        runtime.schedule_person_recreation(person_id, due_at)
    from world.v3.recreation_pressure import sync_person_recreation_timers
    sync_person_recreation_timers(runtime, Run.objects.get(pk=run_id))
    runtime.replace_water_journey_timers(dict(snapshot.water_timers))
    runtime.replace_sleep_timers(dict(snapshot.sleep_timers))
    if not runtime_snapshot_is_current(
            snapshot, owner_id=owner_id, fencing_generation=fencing_generation):
        runtime.invalidate()
        raise RunRuntimeOwnershipError("Run changed while its runtime snapshot was being built")
    return runtime


@transaction.atomic
def create_run(start: HotelStart, settings: HotelSettings, *, scenario_definition_version=None) -> Run:
    """Persist a declared v3 start without invoking v2 bootstrap policy."""
    preset = resolve_scenario(start.code)
    if scenario_definition_version is not None and preset is not None:
        if preset.code.value != "first_hotel" or scenario_definition_version not in {"2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
            raise ValueError("scenario definition override is unsupported")
        preset = preset.model_copy(update={"version": scenario_definition_version})
    checkin_enabled = bool(
        preset is not None and preset.code.value == "first_hotel"
        and preset.version in {"3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}
    )
    if checkin_enabled and start.guest_count not in {1, 4, 12}:
        raise ValueError("first-hotel check-in definitions support guest counts 1, 4, or 12")
    scheduled_guest_offsets = {}
    arrival_policy = None
    if checkin_enabled:
        if preset.version == "3":
            scheduled_guest_offsets = {"guest-001": 1800, "guest-002": 1800}
            arrival_policy = {
                "seconds_after_start": 1800,
                "arrivals_by_guest_count": {"1": 0, "4": 2, "12": 2},
            }
        else:
            scheduled_guest_offsets = {"guest-001": 1800, "guest-002": 2700}
            arrival_policy = {
                "seconds_after_start_by_guest_code": scheduled_guest_offsets,
                "arrivals_by_guest_count": {"1": 0, "4": 2, "12": 2},
            }
    scheduled_guest_codes = set(scheduled_guest_offsets) if start.guest_count > 1 else set()
    seeded_names = (guest_names_for(
        settings.seed, [f"guest-{index:03d}" for index in range(1, start.guest_count + 1)],
    ) if preset is not None and preset.code.value == "first_hotel" and preset.version in {"18", "19", "20", "21", "22", "23"} else {})
    seeded_demographics = bool(
        preset is not None and preset.code.value == "first_hotel" and preset.version in {"18", "19", "20", "21", "22", "23"}
    )
    def person_gender(person_code: str) -> str:
        if seeded_demographics:
            return seeded_gender_for(settings.seed, person_code)
        return "unspecified"
    run = Run.objects.create(
        execution_version=Run.ExecutionVersion.V3,
        provider_attempt_contract_version=2,
        scenario=start.code,
        scenario_manifest=(scenario_manifest_for_preset(preset) if preset is not None else None),
        v3_configuration={
            "contract": f"v3.first_hotel.v{preset.version}" if checkin_enabled
            else "v3.declared_hotel.v1",
            "start": {
                "code": start.code,
                "start_time": start.start_time,
                "guest_count": start.guest_count,
                "cook_count": start.cook_count,
                "housekeeper_count": start.housekeeper_count,
            },
            **({"arrival_policy": arrival_policy} if checkin_enabled else {}),
            "effective_settings": {
                "meal_preparation_seconds": settings.meal_preparation_seconds,
                "meal_eating_seconds": settings.meal_eating_seconds,
                "meal_slot_capacity": settings.meal_slot_capacity,
                "room_cleaning_seconds": settings.room_cleaning_seconds,
                "restaurant_tables": settings.restaurant_tables,
                "seed": settings.seed,
                **({"meal_service_windows": resolve_v3_meal_windows()} if preset is not None
                    and preset.code.value == "first_hotel" and preset.version in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"} else {}),
                **({"guest_arrival_attention": {
                    "salience_basis_points": 8_000,
                    "engaged_attention_basis_points": 5_000,
                }} if preset is not None and preset.code.value == "first_hotel"
                    and preset.version in {"9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"} else {}),
            },
        },
        simulation_time=start.start_time,
        seed=settings.seed,
        meal_slot_capacity=settings.meal_slot_capacity,
        meal_preparation_seconds=settings.meal_preparation_seconds,
        meal_eating_seconds=settings.meal_eating_seconds,
        guest_room_cleaning_seconds=settings.room_cleaning_seconds,
        bootstrap_ruleset=("v3.declared_hotel.v21" if checkin_enabled and preset.version == "23"
                           else "v3.declared_hotel.v20" if checkin_enabled and preset.version == "22"
                           else "v3.declared_hotel.v19" if checkin_enabled and preset.version == "21"
                           else "v3.declared_hotel.v18" if checkin_enabled and preset.version == "20"
                           else "v3.declared_hotel.v17" if checkin_enabled and preset.version == "19"
                           else "v3.declared_hotel.v16" if checkin_enabled and preset.version == "18"
                           else "v3.declared_hotel.v15" if checkin_enabled and preset.version == "17"
                           else "v3.declared_hotel.v14" if checkin_enabled and preset.version == "16"
                           else "v3.declared_hotel.v13" if checkin_enabled and preset.version == "15"
                           else "v3.declared_hotel.v12" if checkin_enabled and preset.version == "14"
                           else "v3.declared_hotel.v11" if checkin_enabled and preset.version == "13"
                           else "v3.declared_hotel.v10" if checkin_enabled and preset.version == "12"
                           else "v3.declared_hotel.v9" if checkin_enabled and preset.version == "11"
                           else "v3.declared_hotel.v8" if checkin_enabled and preset.version == "10"
                           else "v3.declared_hotel.v7" if checkin_enabled and preset.version == "9"
                           else "v3.declared_hotel.v6" if checkin_enabled and preset.version == "8"
                           else "v3.declared_hotel.v5" if checkin_enabled and preset.version == "7"
                           else "v3.declared_hotel.v4" if checkin_enabled and preset.version == "6"
                           else "v3.declared_hotel.v3"),
    )
    from world.scenarios.manifest import run_supports_first_hotel_time_of_day_guest_fatigue
    initial_guest_fatigue_enabled = run_supports_first_hotel_time_of_day_guest_fatigue(run)
    hydration_enabled = run_supports_first_hotel_hydration(run)
    personal_thirst_enabled = run_supports_first_hotel_personal_thirst_profile(run)
    recreation_growth_enabled = run_supports_first_hotel_guest_recreation_growth(run)
    reading_enabled = run_supports_first_hotel_guest_reading(run)
    staff_recreation_enabled = run_supports_first_hotel_staff_recreation(run)
    seeded_staff_names = {}
    if run_supports_first_hotel_staff_names(run):
        staff_codes = ["staff-manager", "staff-deputy", "staff-head-chef"]
        if checkin_enabled:
            staff_codes.extend(f"receptionist-{index:03d}" for index in range(1, 4))
        staff_codes.extend(f"housekeeper-{index:03d}"
                           for index in range(1, start.housekeeper_count + 1))
        staff_codes.extend(f"cook-{index:03d}" for index in range(1, start.cook_count + 1))
        seeded_staff_names = staff_names_for(
            settings.seed,
            {code: seeded_gender_for(settings.seed, code) for code in staff_codes},
        )
    def thirst_fields(person_code: str, *, staff: bool = False) -> dict:
        if not hydration_enabled:
            return {}
        if personal_thirst_enabled:
            profile = thirst_profile_for(
                settings.seed, person_code,
                occurrence="initial-staff" if staff else "initial-guest",
            )
            return {
                "thirst": profile.initial_thirst,
                "thirst_growth_per_hour": profile.growth_per_hour,
                "thirst_tolerance": profile.tolerance,
                "thirst_growth_remainder": 0,
            }
        return {"thirst_growth_per_hour": "0.06000", "thirst_growth_remainder": 0}

    def staff_recreation_fields(person_code: str) -> dict:
        if not staff_recreation_enabled:
            return {}
        profile = recreation_profile_for(
            settings.seed, person_code, occurrence="initial-staff",
        )
        return {
            "recreation": Decimal("0.000"),
            "recreation_growth_per_hour": profile.growth_per_hour,
            "recreation_growth_remainder": 0,
        }

    def offered_activities(*activities: str) -> list[str]:
        return [*activities, "drink_water"] if hydration_enabled else list(activities)

    locations = {
        "lobby": Location.objects.create(
            run=run, code="lobby", name="Lobby", x=0, y=0,
            activities=offered_activities(*(["rest", "read"]
                                             if reading_enabled or staff_recreation_enabled
                                             else ["rest"])),
            capacities={}, access_roles=[],
            known_to_roles=["guest", "staff"],
        ),
        "restaurant": Location.objects.create(
            run=run, code="restaurant", name="Restaurant", x=100, y=0,
            activities=offered_activities("eat"), capacities={}, access_roles=[],
            known_to_roles=["guest", "staff"],
        ),
        "kitchen": Location.objects.create(
            run=run, code="kitchen", name="Kitchen", x=200, y=0,
            activities=offered_activities("prepare_meal"), capacities={},
            access_roles=["staff"], known_to_roles=["staff"],
        ),
        "staffroom": Location.objects.create(
            run=run, code="staffroom", name="Staffroom", x=0, y=100,
            activities=offered_activities(*(["sleep", "read"] if staff_recreation_enabled
                                             else ["sleep"])), capacities={}, access_roles=["staff"],
            known_to_roles=["staff"],
        ),
    }
    if reading_enabled:
        locations["lounge"] = Location.objects.create(
            run=run, code="lounge", name="Lounge", x=50, y=100,
            activities=["read"], capacities={}, access_roles=[],
            known_to_roles=["guest", "staff"],
        )
    for index in range(1, start.guest_count + 1):
        code = f"room-{index:03d}"
        room_activities = ["sleep"]
        room_capacities = {}
        if run_supports_first_hotel_guest_tv_recreation(run):
            room_activities.append("watch_tv")
            room_capacities["watch_tv"] = 1
        if reading_enabled:
            room_activities.append("read")
        locations[code] = Location.objects.create(
            run=run, code=code, name=f"Guest room {index}", x=index * 10, y=200,
            activities=offered_activities(*room_activities), capacities=room_capacities,
            access_roles=["guest", "staff"],
            known_to_roles=["guest", "staff"],
        )
    for origin, destination in combinations(locations.values(), 2):
        Connection.objects.bulk_create([
            Connection(run=run, origin=origin, destination=destination, travel_seconds=60),
            Connection(run=run, origin=destination, destination=origin, travel_seconds=60),
        ])
    manager = Person.objects.create(
        run=run, code="staff-manager",
        name=seeded_staff_names.get("staff-manager", "Hotel manager"), role=Person.Role.STAFF,
        job_code=StaffJobName.HOTEL_MANAGER.value,
        staff_schedule_code=StaffScheduleName.DAY_MANAGER.value,
        age=40, gender=person_gender("staff-manager"), location=locations["lobby"],
        **thirst_fields("staff-manager", staff=True),
        **staff_recreation_fields("staff-manager"),
        **_staff_pressure_fields(settings.seed, "staff-manager"),
    )
    if preset is not None and preset.version in {"8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
        Person.objects.create(
            run=run, code="staff-deputy",
            name=seeded_staff_names.get("staff-deputy", "Deputy manager"), role=Person.Role.STAFF,
            job_code=StaffJobName.DEPUTY_MANAGER.value,
            staff_schedule_code=StaffScheduleName.OVERNIGHT_DEPUTY.value,
            supervisor=manager, age=40, gender=person_gender("staff-deputy"), location=locations["lobby"],
            **thirst_fields("staff-deputy", staff=True),
            **staff_recreation_fields("staff-deputy"),
            **_staff_pressure_fields(settings.seed, "staff-deputy"),
        )
    head_chef = Person.objects.create(
        run=run, code="staff-head-chef",
        name=seeded_staff_names.get("staff-head-chef", "Head chef"), role=Person.Role.STAFF,
        job_code=StaffJobName.HEAD_CHEF.value,
        staff_schedule_code=StaffScheduleName.DAY_HEAD_CHEF.value,
        supervisor=manager, age=40, gender=person_gender("staff-head-chef"), location=locations["kitchen"],
        **thirst_fields("staff-head-chef", staff=True),
        **staff_recreation_fields("staff-head-chef"),
        **_staff_pressure_fields(settings.seed, "staff-head-chef"),
    )
    if checkin_enabled:
        reception_rota = (
            StaffScheduleName.R_DAY_RECEPTION,
            StaffScheduleName.R_SWING_RECEPTION,
            StaffScheduleName.R_NIGHT_RECEPTION,
        )
        for index, schedule in enumerate(reception_rota, start=1):
            Person.objects.create(
                run=run,
                code=f"receptionist-{index:03d}",
                name=seeded_staff_names.get(f"receptionist-{index:03d}", f"Receptionist {index}"),
                role=Person.Role.STAFF,
                job_code=StaffJobName.RECEPTIONIST.value,
                staff_schedule_code=schedule.value,
                supervisor=manager,
                age=30,
                gender=person_gender(f"receptionist-{index:03d}"),
                location=locations["lobby"],
                **thirst_fields(f"receptionist-{index:03d}", staff=True),
                **staff_recreation_fields(f"receptionist-{index:03d}"),
                **_staff_pressure_fields(settings.seed, f"receptionist-{index:03d}"),
            )
    in_house_indices = [
        index for index in range(1, start.guest_count + 1)
        if f"guest-{index:03d}" not in scheduled_guest_codes
    ]
    for index in in_house_indices:
        room = locations[f"room-{index:03d}"]
        guest_code = f"guest-{index:03d}"
        hunger_profile = profile_for(settings.seed, guest_code)
        fatigue_profile = fatigue_profile_for(settings.seed, guest_code)
        from world.v3.sleep import initial_guest_fatigue
        initial_fatigue, initial_fatigue_remainder = (
            initial_guest_fatigue(settings.seed, guest_code, start.start_time,
                                  fatigue_profile.growth_per_hour)
            if initial_guest_fatigue_enabled else (Decimal("0"), 0)
        )
        recreation_profile = recreation_profile_for(settings.seed, guest_code)
        guest = Person.objects.create(
            run=run, code=guest_code, name=seeded_names.get(guest_code, f"Guest {index}"),
            role=Person.Role.GUEST, age=30, gender=person_gender(guest_code), location=room,
            hunger=0, hunger_growth_per_hour=hunger_profile.growth_per_hour,
            hunger_tolerance=hunger_profile.tolerance, hunger_growth_remainder=0,
            fatigue_growth_per_hour=fatigue_profile.growth_per_hour,
            fatigue_tolerance=fatigue_profile.tolerance,
            fatigue_recovery_seconds=fatigue_profile.recovery_seconds,
            fatigue=initial_fatigue,
            fatigue_growth_remainder=initial_fatigue_remainder,
            recreation=(Decimal("0.45") if run_supports_first_hotel_guest_tv_recreation(run)
                        else Decimal("0")),
            recreation_growth_per_hour=(recreation_profile.growth_per_hour
                                        if recreation_growth_enabled else None),
            recreation_growth_remainder=0,
            **thirst_fields(guest_code),
        )
        V3GuestRoomAssignment.objects.create(
            run=run, person=guest, room=room, assigned_at=start.start_time,
        )
        V3HousekeepingObligation.objects.create(
            run=run, room=room, due_at=start.start_time,
        )
    if checkin_enabled:
        from world.models import V3ScheduledGuestArrival

        for arrival_order, code in enumerate(sorted(scheduled_guest_codes), start=1):
            hunger_profile = profile_for(settings.seed, code)
            fatigue_profile = fatigue_profile_for(settings.seed, code)
            from world.v3.sleep import initial_guest_fatigue
            initial_fatigue, initial_fatigue_remainder = (
                initial_guest_fatigue(
                    settings.seed, code, start.start_time + scheduled_guest_offsets[code],
                    fatigue_profile.growth_per_hour,
                ) if initial_guest_fatigue_enabled else (Decimal("0"), 0)
            )
            recreation_profile = recreation_profile_for(settings.seed, code)
            V3ScheduledGuestArrival.objects.create(
                run=run,
                guest_code=code,
                arrival_order=arrival_order,
                due_at=start.start_time + scheduled_guest_offsets[code],
                profile={
                    "name": seeded_names.get(code, f"Guest {int(code[-3:])}"),
                    "age": 30,
                    "gender": person_gender(code),
                    "hunger_growth_per_hour": str(hunger_profile.growth_per_hour),
                    "hunger_tolerance": str(hunger_profile.tolerance),
                    "fatigue_growth_per_hour": str(fatigue_profile.growth_per_hour),
                    "fatigue_tolerance": str(fatigue_profile.tolerance),
                    "fatigue_recovery_seconds": fatigue_profile.recovery_seconds,
                    "initial_fatigue": str(initial_fatigue),
                    "initial_fatigue_growth_remainder": initial_fatigue_remainder,
                    "thirst_growth_per_hour": (
                        str(thirst_profile_for(settings.seed, code).growth_per_hour)
                        if personal_thirst_enabled else "0.06000" if hydration_enabled else None
                    ),
                    "thirst_tolerance": (
                        str(thirst_profile_for(settings.seed, code).tolerance)
                        if personal_thirst_enabled else None
                    ),
                    "initial_thirst": (
                        str(thirst_profile_for(settings.seed, code).initial_thirst)
                        if personal_thirst_enabled else "0.000"
                    ),
                    "recreation": "0.45" if run_supports_first_hotel_guest_tv_recreation(run) else "0",
                    "recreation_growth_per_hour": (
                        str(recreation_profile.growth_per_hour)
                        if recreation_growth_enabled else None
                    ),
                },
                status=V3ScheduledGuestArrival.Status.PENDING,
            )
    for index in range(1, start.housekeeper_count + 1):
        Person.objects.create(
            run=run, code=f"housekeeper-{index:03d}",
            name=seeded_staff_names.get(f"housekeeper-{index:03d}", f"Housekeeper {index}"),
            role=Person.Role.STAFF, job_code=StaffJobName.HOUSEKEEPER.value,
            staff_schedule_code=StaffScheduleName.DAY_HOUSEKEEPER.value,
            supervisor=manager,
            age=30,
            gender=person_gender(f"housekeeper-{index:03d}"),
            location=locations["staffroom"],
            **thirst_fields(f"housekeeper-{index:03d}", staff=True),
            **staff_recreation_fields(f"housekeeper-{index:03d}"),
            **_staff_pressure_fields(settings.seed, f"housekeeper-{index:03d}"),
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
            run=run, code=f"cook-{index:03d}",
            name=seeded_staff_names.get(f"cook-{index:03d}", f"Cook {index}"),
            role=Person.Role.STAFF, job_code=StaffJobName.COOK.value,
            staff_schedule_code=schedule.value,
            supervisor=head_chef,
            age=30,
            gender=person_gender(f"cook-{index:03d}"),
            location=locations["kitchen"],
            **thirst_fields(f"cook-{index:03d}", staff=True),
            **staff_recreation_fields(f"cook-{index:03d}"),
            **_staff_pressure_fields(settings.seed, f"cook-{index:03d}"),
        )
    if hydration_enabled:
        _seed_scenario_water_source_knowledge(run)
    from world.scenarios.manifest import run_supports_first_hotel_checkin
    if run_supports_first_hotel_checkin(run):
        _seed_initial_room_knowledge(run)
    if (scenario_manifest_payload(run) or {}).get("definition_version") in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}:
        _seed_initial_meal_schedule_knowledge(run)
    if reading_enabled:
        for guest in Person.objects.filter(run=run, role=Person.Role.GUEST).order_by("code"):
            seed_guest_reading_place_knowledge(run, guest)
    if staff_recreation_enabled:
        for staff in Person.objects.filter(run=run, role=Person.Role.STAFF).order_by("code"):
            seed_staff_reading_place_knowledge(run, staff)
    for index in range(1, settings.restaurant_tables + 1):
        RestaurantTable.objects.create(run=run, code=f"table-{index:02d}", seat_capacity=2)
    return run


def _seed_scenario_water_source_knowledge(run: Run) -> None:
    """Persist each owner's declared first-hotel source knowledge at Run start."""
    from world.v3.events import append_event

    locations = list(run.locations.order_by("code"))
    for person in run.people.order_by("code"):
        sources = [
            location for location in locations
            if "drink_water" in location.activities and person.role in location.known_to_roles
        ]
        if not sources:
            continue
        source_codes = [location.code for location in sources]
        event = append_event(
            run, "v3.scenario.water_sources_known", at=run.simulation_time,
            person_id=person.pk, actors=(person.code,), location_id=person.location_id,
            payload={"source_location_codes": source_codes, "definition_version": "2"},
        )
        Evidence.objects.bulk_create([
            Evidence(
                run=run, owner=person, subject_kind=EvidenceSubjectKind.WORLD.value,
                subject_code=location.code,
                predicate=EvidencePredicate.WATER_SOURCE_OFFERED.value,
                value=True, kind=EvidenceKind.GENERATED.value,
                source="first_hotel_definition_v2",
                learned_at=run.simulation_time, effective_at=run.simulation_time,
                event=event,
            )
            for location in sources
        ])


def seed_guest_reading_place_knowledge(run: Run, guest: Person, *, source_event=None) -> None:
    """Give one guest owner-scoped facts about public places that offer reading."""
    from world.knowledge.contracts import EvidencePredicate
    from world.v3.events import append_event

    places = list(run.locations.filter(
        code__in=("lobby", "lounge"),
    ).order_by("code"))
    places = [place for place in places if "read" in place.activities
              and guest.role == Person.Role.GUEST
              and guest.role in place.known_to_roles]
    if not places:
        return
    existing_codes = set(Evidence.objects.filter(
        run=run, owner=guest,
        predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
        subject_code__in=[place.code for place in places],
    ).values_list("subject_code", flat=True))
    places = [place for place in places if place.code not in existing_codes]
    if not places:
        return
    event = source_event or append_event(
        run, "v3.scenario.reading_places_known", at=run.simulation_time,
        person_id=guest.pk, actors=(guest.code,),
        payload={"place_codes": [place.code for place in places]},
    )
    for place in places:
        Evidence.objects.get_or_create(
            run=run, owner=guest, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=place.code,
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
            event=event,
            defaults={
                "value": {"activity_code": "read", "place_code": place.code},
                "kind": EvidenceKind.GENERATED.value,
                "source": ("guest_arrival" if source_event else
                           "first_hotel_definition_v14" if run_supports_first_hotel_public_guest_meal_origins(run)
                           else "first_hotel_definition_v13"),
                "learned_at": event.simulation_time,
                "effective_at": event.simulation_time,
            },
        )


def _seed_initial_room_knowledge(run: Run) -> None:
    """Record each in-house guest's own room as an initial scenario fact."""
    manifest = scenario_manifest_payload(run)
    Evidence.objects.bulk_create([
        Evidence(
            run=run,
            owner=assignment.person,
            subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=assignment.room.code,
            predicate=EvidencePredicate.PERSONAL_ROOM_ASSIGNMENT.value,
            value={"room_code": assignment.room.code},
            kind=EvidenceKind.GENERATED.value,
            source=f"first_hotel_definition_v{manifest['definition_version']}",
            learned_at=run.simulation_time,
            effective_at=run.simulation_time,
            event=None,
        )
        for assignment in V3GuestRoomAssignment.objects.filter(
            run=run,
        ).select_related("person", "room").order_by("person__code")
    ])


def seed_staff_reading_place_knowledge(run: Run, staff: Person) -> None:
    """Persist owner-scoped facts for communal staff reading places only."""
    from world.v3.events import append_event

    places = [place for place in run.locations.filter(
        code__in=("staffroom", "lobby", "lounge"),
    ).order_by("code") if "read" in place.activities
        and staff.role in place.known_to_roles
        and (not place.access_roles or staff.role in place.access_roles)]
    if not places:
        return
    event = append_event(
        run, "v3.staff.reading_places_known", at=run.simulation_time,
        person_id=staff.pk, actors=(staff.code,), location_id=staff.location_id,
        payload={"place_codes": [place.code for place in places]},
    )
    Evidence.objects.bulk_create([
        Evidence(
            run=run, owner=staff, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code=place.code,
            predicate=EvidencePredicate.READING_PLACE_OFFERED.value,
            value={"activity_code": "read", "place_code": place.code},
            kind=EvidenceKind.GENERATED.value,
            source=f"first_hotel_definition_{scenario_manifest_payload(run)['definition_version']}",
            learned_at=run.simulation_time, effective_at=run.simulation_time,
            event=event,
        )
        for place in places
    ])


def _seed_initial_meal_schedule_knowledge(run: Run) -> None:
    """Record saved meal hours for guests and role-appropriate staff owners."""
    from world.scenarios.manifest import run_supports_first_hotel_staff_meal_opportunities

    windows = run.v3_configuration["effective_settings"]["meal_service_windows"]
    owners = [assignment.person for assignment in V3GuestRoomAssignment.objects.filter(
        run=run,
    ).select_related("person").order_by("person__code")]
    staff_owners = run.people.filter(role=Person.Role.STAFF)
    if not run_supports_first_hotel_staff_meal_opportunities(run):
        staff_owners = staff_owners.filter(job_code=StaffJobName.RECEPTIONIST.value)
    owners.extend(staff_owners.order_by("code"))
    Evidence.objects.bulk_create([
        Evidence(
            run=run, owner=owner, subject_kind=EvidenceSubjectKind.WORLD.value,
            subject_code="restaurant",
            predicate=EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
            value=windows, kind=EvidenceKind.GENERATED.value,
            source=(f"first_hotel_definition_v{scenario_manifest_payload(run)['definition_version']}"
                    if run_supports_first_hotel_staff_meal_opportunities(run)
                    and owner.role == Person.Role.STAFF else "first_hotel_definition_v5"),
            learned_at=run.simulation_time,
            effective_at=run.simulation_time, event=None,
        )
        for owner in owners
    ])


def _staff_pressure_fields(seed: int, person_code: str) -> dict:
    """Return stable staff pressure profiles on a draw stream separate from guests."""
    hunger_profile = profile_for(seed, person_code, occurrence="initial-staff")
    fatigue_profile = fatigue_profile_for(seed, person_code, occurrence="initial-staff")
    return {
        "hunger_growth_per_hour": hunger_profile.growth_per_hour,
        "hunger_tolerance": hunger_profile.tolerance,
        "hunger_growth_remainder": 0,
        "fatigue_growth_per_hour": fatigue_profile.growth_per_hour,
        "fatigue_tolerance": fatigue_profile.tolerance,
        "fatigue_recovery_seconds": fatigue_profile.recovery_seconds,
        "fatigue_growth_remainder": 0,
    }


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
        _grow_person_hunger(run, outcome.simulation_time - run.simulation_time,
                           outcome.simulation_time)
        _grow_person_recreation(run, run.simulation_time, outcome.simulation_time)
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
    due_meal_service_waits = runtime.take_due_meal_service_waits(at)
    due_housekeeping = runtime.take_due_housekeeping(at)
    due_hunger = runtime.take_due_person_hunger(at)
    due_fatigue = runtime.take_due_person_fatigue(at)
    due_thirst = runtime.take_due_person_thirst(at)
    due_recreation_boundaries = runtime.take_due_person_recreation(at)
    due_cook_returns = list(V3CookReturnJourney.objects.filter(
        run_id=run_id, status=V3CookReturnJourney.Status.TRAVELLING,
        arrival_due_at=at,
    ).order_by("arrival_due_at", "pk").values_list("pk", flat=True))
    due_receptionist_returns = list(V3ReceptionistReturnJourney.objects.filter(
        run_id=run_id, status=V3ReceptionistReturnJourney.Status.TRAVELLING,
        arrival_due_at=at,
    ).order_by("arrival_due_at", "pk").values_list("pk", flat=True))
    due_water = runtime.take_due_water_journeys(at)
    due_sleep = runtime.take_due_sleep(at)
    due_recreation = list(V3RecreationEpisode.objects.filter(
        run_id=run_id,
    ).filter(
        Q(status=V3RecreationEpisode.Status.TRAVELLING, arrival_due_at=at)
        | Q(status__in=(V3RecreationEpisode.Status.WATCHING,
                       V3RecreationEpisode.Status.READING), activity_due_at=at),
    ).order_by("selected_at", "pk").values_list("pk", flat=True))
    attended = set(attended_order_ids)
    try:
        with transaction.atomic():
            run = Run.objects.select_for_update().get(pk=run_id)
            assert_run_lease_locked(run_id, owner_id, fencing_generation)
            if run.execution_version != Run.ExecutionVersion.V3:
                raise ValueError("v3 boundary cannot mutate a v2 Run")
            if run.revision != runtime.identity.revision:
                raise RunRuntimeOwnershipError("Run changed since runtime reconstruction")
            if run.decision_state_version != runtime.identity.decision_state_version:
                raise RunRuntimeOwnershipError("Run decision state changed since runtime reconstruction")
            from world.v3.choices import next_choice_available
            if next_choice_available(run):
                from world.decision import DecisionError

                raise DecisionError(
                    "person_choice_due",
                    "Resolve the available v3 person choice before advancing",
                )
            if at < run.simulation_time:
                raise ValueError("v3 boundary cannot move simulation time backwards")
            if (run.observation_end_seconds is not None
                    and at > run.observation_end_seconds):
                raise ValueError("v3 boundary cannot pass the Run observation end")
            arrivals = list(run.v3_scheduled_guest_arrivals.select_for_update().filter(
                status="pending", due_at=at,
            ).order_by("arrival_order", "guest_code"))
            arrival_observers = ()
            arrival_awareness_enabled = False
            if arrivals:
                from world.scenarios.manifest import run_supports_first_hotel_arrival_awareness

                if run_supports_first_hotel_arrival_awareness(run):
                    arrival_awareness_enabled = True
                    from world.v3.awareness import snapshot_guest_arrival_observers

                    arrival_observers = snapshot_guest_arrival_observers(run)
            elapsed_seconds = at - run.simulation_time
            _grow_person_hunger(run, elapsed_seconds, at)
            _grow_person_fatigue(run, elapsed_seconds, at)
            _grow_person_thirst(run, elapsed_seconds)
            recreation_pressure_reached = _grow_person_recreation(
                run, run.simulation_time, at,
            )
            # Domain boundary helpers validate against the committed Run clock.
            # Keep this update inside the transaction so every settlement and
            # its clock still roll back together on failure.
            run.simulation_time = at
            run.save(update_fields=["simulation_time"])
            from world.v3.restaurant import close_unseated_orders_at_service_close
            closed_before_seating = close_unseated_orders_at_service_close(run, at)
            due_eating = list(V3RestaurantOrder.objects.select_for_update().filter(
                run=run, pk__in=due_ids, status=V3RestaurantOrder.Status.EATING,
                eating_due_at=at,
            ).select_related("person").order_by("arrival_order", "person_id"))
            if due_eating:
                from world.v3.restaurant import allocate_waiters, settle_eating

                for order in due_eating:
                    settle_eating(run, order, at)
                allocate_waiters(run, at)
            orders = list(V3RestaurantOrder.objects.select_for_update().filter(
                run=run, pk__in=due_ids,
            ).filter(
                Q(status=V3RestaurantOrder.Status.PREPARING, preparation_due_at=at)
                | Q(status__in=(V3RestaurantOrder.Status.TRAVELLING,
                               V3RestaurantOrder.Status.RETURNING), arrival_due_at=at)
                | Q(status=V3RestaurantOrder.Status.WAITING, patience_deadline=at),
            ).order_by("arrival_order", "person_id"))
            # Release tables from due preparation outcomes before arrivals at
            # the same clock boundary choose seating versus waiting.
            orders.sort(key=lambda order: (
                0 if order.status == V3RestaurantOrder.Status.PREPARING else
                1 if order.status in (V3RestaurantOrder.Status.TRAVELLING,
                                      V3RestaurantOrder.Status.RETURNING) else 2,
                order.arrival_order, order.person_id,
            ))
            arrived_orders = []
            settled_orders = []
            settled_order_ids_by_cook = {}
            wait_deadline_due = False
            arrived_guests = []
            for order in orders:
                if order.status == V3RestaurantOrder.Status.WAITING:
                    wait_deadline_due = True
                    continue
                if order.status in (V3RestaurantOrder.Status.TRAVELLING,
                                    V3RestaurantOrder.Status.RETURNING):
                    from world.v3.restaurant import arrive_from_travel

                    moved = arrive_from_travel(order.pk, at)
                    arrived_orders.append(moved.pk)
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
                order.seated_wait_review_at = None
                order.save(update_fields=["status", "meal_outcome",
                                          "seated_wait_review_at"])
                from world.v3.events import append_event

                append_event(
                    run, "v3.kitchen.preparation_settled", at=at,
                    person_id=order.person_id,
                    actors=tuple(code for code in (
                        order.person.code, order.cook.code if order.cook_id else None,
                    ) if code), location_id=order.person.location_id,
                    payload={"order_id": order.pk, "outcome": order.meal_outcome,
                             "responsible_cook_code": (
                                 order.cook.code if order.cook_id else None
                             ), "diner_present": diner_present,
                             "cook_attended": cook_attending},
                )
                settled_orders.append(order.pk)
                if order.cook_id is not None:
                    settled_order_ids_by_cook.setdefault(order.cook_id, []).append(order.pk)
            if settled_order_ids_by_cook:
                from world.v3.restaurant import fill_committed_cook_slots
                fill_committed_cook_slots(
                    run, at, cook_ids=settled_order_ids_by_cook,
                    completed_order_ids_by_cook=settled_order_ids_by_cook,
                )
            continued_meals = []
            from world.scenarios.manifest import run_supports_first_hotel_restaurant_lifecycle
            if run_supports_first_hotel_restaurant_lifecycle(run):
                from world.v3.choices import ready_meal_has_competing_choice
                from world.v3.restaurant import continue_prepared_meal

                for order_id in settled_orders:
                    ready_order = V3RestaurantOrder.objects.select_related(
                        "person", "person__location",
                    ).filter(pk=order_id, status=V3RestaurantOrder.Status.READY).first()
                    if (ready_order is not None
                            and not ready_meal_has_competing_choice(run, ready_order)):
                        eating = continue_prepared_meal(run, ready_order.pk, at)
                        continued_meals.append({
                            "order_id": eating.pk,
                            "choice_request_id": eating.consumption_choice_request_id,
                            "eating_due_at": eating.eating_due_at,
                        })
            if wait_deadline_due:
                from world.v3.restaurant import allocate_waiters

                allocate_waiters(run, at)
            settled_cook_returns = []
            if due_cook_returns:
                from world.v3.restaurant import settle_cook_return_journey
                for journey_id in due_cook_returns:
                    journey = settle_cook_return_journey(run, journey_id, at)
                    settled_cook_returns.append({
                        "journey_id": journey.pk, "status": journey.status,
                        "order_id": journey.order_id,
                        "failure_code": journey.failure_code,
                    })
            settled_receptionist_returns = []
            if due_receptionist_returns:
                from world.v3.checkin import settle_receptionist_return_journey
                for journey_id in due_receptionist_returns:
                    journey = settle_receptionist_return_journey(run, journey_id, at)
                    settled_receptionist_returns.append({
                        "journey_id": journey.pk, "status": journey.status,
                        "checkin_id": journey.checkin_id,
                        "failure_code": journey.failure_code,
                    })
            if arrivals:
                from world.v3.events import append_event

                lobby = run.locations.get(code="lobby")
                for arrival in arrivals:
                    profile = arrival.profile
                    guest = Person.objects.create(
                        run=run,
                        code=arrival.guest_code,
                        name=profile["name"],
                        role=Person.Role.GUEST,
                        age=profile["age"],
                        gender=profile["gender"],
                        location=lobby,
                        hunger=0,
                        hunger_growth_per_hour=profile["hunger_growth_per_hour"],
                        hunger_tolerance=profile["hunger_tolerance"],
                        hunger_growth_remainder=0,
                        fatigue_growth_per_hour=profile["fatigue_growth_per_hour"],
                        fatigue_tolerance=profile["fatigue_tolerance"],
                        fatigue_recovery_seconds=profile["fatigue_recovery_seconds"],
                        fatigue=profile.get("initial_fatigue", "0.000"),
                        fatigue_growth_remainder=profile.get("initial_fatigue_growth_remainder", 0),
                        thirst_growth_per_hour=profile["thirst_growth_per_hour"],
                        thirst_tolerance=profile.get("thirst_tolerance"),
                        thirst=profile.get("initial_thirst", "0.000"),
                        thirst_growth_remainder=0 if profile["thirst_growth_per_hour"] is not None else None,
                        recreation=profile.get("recreation", "0"),
                        recreation_growth_per_hour=profile.get("recreation_growth_per_hour"),
                        recreation_growth_remainder=0,
                    )
                    event = append_event(
                        run, "v3.guest.arrived", at=at, person_id=guest.pk,
                        actors=(guest.code,), location_id=lobby.pk,
                        payload={"arrival_id": arrival.pk, "arrival_order": arrival.arrival_order},
                    )
                    from world.scenarios.manifest import run_supports_first_hotel_guest_reading
                    if run_supports_first_hotel_guest_reading(run):
                        seed_guest_reading_place_knowledge(run, guest, source_event=event)
                    if arrival_awareness_enabled:
                        from world.v3.awareness import record_guest_arrival_observations

                        record_guest_arrival_observations(run, event, arrival_observers)
                    arrival.person = guest
                    arrival.status = "arrived"
                    arrival.arrived_at = at
                    arrival.next_checkin_prompt_at = at
                    arrival.save(update_fields=[
                        "person", "status", "arrived_at", "next_checkin_prompt_at",
                    ])
                    arrived_guests.append({"person_id": guest.pk, "event_sequence": event.sequence})
            prompted_arrivals = list(run.v3_scheduled_guest_arrivals.select_for_update().filter(
                status="arrived", next_checkin_prompt_at=at,
            ).order_by("arrival_order"))
            for arrival in prompted_arrivals:
                arrival.next_checkin_prompt_at = None
                arrival.save(update_fields=["next_checkin_prompt_at"])
            from world.v3.checkin import (
                arrive_in_room, expire_checkin_wait, pause_checkin,
                receptionist_is_present, receptionist_is_at_lobby_and_able,
                settle_checkin_service,
            )
            settled_checkins = []
            due_checkins = list(V3GuestCheckIn.objects.select_for_update().filter(
                run=run,
            ).filter(
                Q(status=V3GuestCheckIn.Status.WAITING, patience_deadline=at)
                | Q(status=V3GuestCheckIn.Status.SERVICING, service_due_at=at)
                | Q(status=V3GuestCheckIn.Status.TRAVELLING, travel_due_at=at)
                | Q(status=V3GuestCheckIn.Status.SERVICING,
                    receptionist__isnull=False,
                    receptionist__location__code="lobby"),
            ).select_related("guest", "receptionist", "reserved_room").order_by("request_order"))
            for checkin in due_checkins:
                if checkin.status == V3GuestCheckIn.Status.WAITING:
                    if checkin.patience_deadline == at:
                        expire_checkin_wait(run, checkin, at)
                        settled_checkins.append({"checkin_id": checkin.pk, "status": checkin.status})
                elif checkin.status == V3GuestCheckIn.Status.TRAVELLING:
                    if checkin.travel_due_at == at:
                        arrive_in_room(run, checkin, at)
                        settled_checkins.append({"checkin_id": checkin.pk, "status": checkin.status})
                elif checkin.service_due_at == at:
                    settle_checkin_service(run, checkin, at)
                    settled_checkins.append({"checkin_id": checkin.pk, "status": checkin.status})
                elif (checkin.service_commitment
                      != V3GuestCheckIn.ServiceCommitment.VOLUNTARY
                      and not receptionist_is_present(checkin.receptionist, at)):
                    from world.codex import StaffDutyStateName, staff_duty_context
                    _, duty, _ = staff_duty_context(
                        checkin.receptionist.staff_schedule_code, at,
                    )
                    pause_checkin(
                        run, checkin, at,
                        reason=("shift_ended" if duty == StaffDutyStateName.OFF_SHIFT
                                else "break_started"),
                    )
                    settled_checkins.append({"checkin_id": checkin.pk, "status": checkin.status})
                elif (checkin.service_commitment
                      == V3GuestCheckIn.ServiceCommitment.VOLUNTARY
                      and not receptionist_is_at_lobby_and_able(checkin.receptionist)):
                    pause_checkin(run, checkin, at, reason="receptionist_departed")
                    settled_checkins.append({"checkin_id": checkin.pk, "status": checkin.status})
            from world.v3.housekeeping import (
                arrive_at_room,
                complete_cleaning,
                expire_entry_permission,
                expire_visit_access,
                finish_housekeeper_exit,
            )

            settled_housekeeping = []
            for visit_id, phase, due_at in due_housekeeping:
                visit_state = V3HousekeepingVisit.objects.filter(pk=visit_id).values_list(
                    "status", flat=True,
                ).first()
                expected_status = {
                    "arrive": V3HousekeepingVisit.Status.TRAVELLING,
                    "expire_access": V3HousekeepingVisit.Status.ACCESS_PENDING,
                    "expire_entry_permission": V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                    "complete_cleaning": V3HousekeepingVisit.Status.CLEANING,
                    "exit_room": (
                        V3HousekeepingVisit.Status.DND_EXITING
                        if visit_state == V3HousekeepingVisit.Status.DND_EXITING
                        else V3HousekeepingVisit.Status.EXITING
                    ),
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
                elif phase == "expire_entry_permission":
                    visit = expire_entry_permission(visit_id, at)
                elif phase == "complete_cleaning":
                    visit = complete_cleaning(visit_id, at)
                elif phase == "exit_room":
                    visit = finish_housekeeper_exit(visit_id, at)
                settled_housekeeping.append({"visit_id": visit.pk, "phase": phase,
                                             "status": visit.status})
            from world.v3.water import settle_water_journey
            settled_water = []
            for journey_id in due_water:
                journey = settle_water_journey(journey_id, at=at)
                settled_water.append({"journey_id": journey.pk, "status": journey.status})
            settled_sleep = []
            for episode_id in due_sleep:
                episode = V3SleepEpisode.objects.filter(pk=episode_id).first()
                if episode is None or episode.status not in ("travelling", "sleeping"):
                    continue
                if episode.status == "travelling":
                    from world.v3.sleep import arrive_for_sleep_boundary
                    episode = arrive_for_sleep_boundary(episode_id, at=at)
                else:
                    from world.v3.sleep import settle_sleep_boundary
                    episode = settle_sleep_boundary(episode_id, at=at)
                settled_sleep.append({"episode_id": episode.pk, "status": episode.status,
                                      "wake_due_at": episode.wake_due_at})
            settled_recreation = []
            from world.v3.recreation import settle_recreation_episode
            for episode_id in due_recreation:
                episode = V3RecreationEpisode.objects.select_for_update().select_related(
                    "person", "location", "choice",
                ).get(pk=episode_id, run=run)
                settle_recreation_episode(run, episode, at)
                deadline_key = ("watch_due_at" if episode.activity_code == "watch_tv"
                                else "activity_due_at")
                settled_recreation.append({
                    "episode_id": episode.pk, "status": episode.status,
                    deadline_key: episode.activity_due_at,
                })
            from world.v3.meal_service_wait import settle_meal_service_wait
            settled_meal_service_waits = []
            for wait_id in due_meal_service_waits:
                wait = settle_meal_service_wait(wait_id, at)
                settled_meal_service_waits.append({"wait_id": wait.pk, "status": wait.status})
            observation_window_ended = (
                run.observation_end_seconds is not None
                and at == run.observation_end_seconds
            )
            if observation_window_ended:
                run.status = Run.Status.PAUSED
            run.revision += 1
            fields = ["revision"]
            if observation_window_ended:
                fields.append("status")
            run.save(update_fields=fields)
            result = {
                "id": run.pk,
                "revision": run.revision,
                "decision_state_version": run.decision_state_version,
                "simulation_time": at,
                "observation_window_ended": observation_window_ended,
                "arrived_orders": arrived_orders,
                "settled_orders": settled_orders,
                "continued_meals": continued_meals,
                "settled_cook_returns": settled_cook_returns,
                "settled_receptionist_returns": settled_receptionist_returns,
                "closed_before_seating": list(closed_before_seating),
                "settled_housekeeping": settled_housekeeping,
                "arrived_guests": arrived_guests,
                "settled_checkins": settled_checkins,
                "settled_water": settled_water,
                "hunger_boundaries": sorted(due_hunger),
                "fatigue_boundaries": sorted(due_fatigue),
                "thirst_boundaries": sorted(due_thirst),
                "recreation_boundaries": sorted(due_recreation_boundaries),
                "recreation_pressure_reached": sorted(recreation_pressure_reached),
                "settled_sleep": settled_sleep,
                "settled_recreation": settled_recreation,
                "settled_meal_service_waits": settled_meal_service_waits,
            }
            complete_run_command_locked(
                run, command_id, owner_id, fencing_generation, result, now=timezone.now(),
            )
        runtime.identity = type(runtime.identity)(
            run_id=run_id, revision=runtime.identity.revision + 1,
            owner_id=runtime.identity.owner_id,
            fencing_generation=runtime.identity.fencing_generation,
            decision_state_version=runtime.identity.decision_state_version,
        )
        from world.v3.housekeeping import sync_housekeeping_timers
        from world.v3.hunger import sync_person_hunger_timers
        from world.v3.restaurant_runtime import sync_restaurant_timers
        from world.v3.sleep import sync_person_fatigue_timers
        from world.v3.thirst import sync_person_thirst_timers
        from world.v3.water import sync_water_timers
        from world.v3.sleep import sync_sleep_timers

        sync_restaurant_timers(runtime, Run.objects.get(pk=run_id))
        from world.v3.meal_service_wait import meal_service_wait_timers
        runtime.replace_meal_service_wait_timers(
            meal_service_wait_timers(Run.objects.get(pk=run_id)),
        )
        sync_housekeeping_timers(runtime, run)
        sync_person_hunger_timers(runtime, Run.objects.get(pk=run_id))
        sync_person_fatigue_timers(runtime, Run.objects.get(pk=run_id))
        sync_person_thirst_timers(runtime, Run.objects.get(pk=run_id))
        from world.v3.recreation_pressure import sync_person_recreation_timers
        sync_person_recreation_timers(runtime, Run.objects.get(pk=run_id))
        sync_water_timers(runtime, Run.objects.get(pk=run_id))
        sync_sleep_timers(runtime, Run.objects.get(pk=run_id))
        return result
    except Exception:
        runtime.invalidate()
        raise


def _grow_person_hunger(run: Run, elapsed_seconds: int, boundary_at: int) -> None:
    """Apply each persisted person's hunger growth once at the durable boundary."""
    if elapsed_seconds <= 0:
        return
    people = Person.objects.select_for_update().filter(
        run=run, hunger_growth_per_hour__isnull=False,
    )
    eating_diner_ids = set(run.v3_restaurant_orders.filter(
        status=V3RestaurantOrder.Status.EATING,
    ).values_list("person_id", flat=True))
    for person in people.iterator():
        if person.pk in eating_diner_ids:
            continue
        if person.hunger_growth_per_hour is None:
            raise ValueError("v3 guest is missing its persisted hunger growth rate")
        person.hunger, person.hunger_growth_remainder = grow_hunger(
            person.hunger, person.hunger_growth_remainder,
            person.hunger_growth_per_hour, elapsed_seconds,
        )
        fields = ["hunger", "hunger_growth_remainder"]
        state = dict(person.pressure_deferrals or {})
        deferral = state.get(PressureName.HUNGER.value)
        if (deferral is not None and deferral.get("review_at") is not None
                and deferral["review_at"] <= boundary_at):
            state[PressureName.HUNGER.value] = {
                "review_at": None,
                "repeat_count": int(deferral.get("repeat_count", 0)),
            }
            person.pressure_deferrals = state
            fields.append("pressure_deferrals")
        person.save(update_fields=fields)


def _grow_person_recreation(run: Run, from_at: int, to_at: int) -> tuple[int, ...]:
    """Grow supported boredom over awake non-work seconds exactly once."""
    if to_at <= from_at:
        return ()
    from world.models import (
        Person, V3CookReturnJourney, V3ReceptionistReturnJourney, V3GuestCheckIn, V3HousekeepingVisit,
        V3RestaurantOrder, V3SleepEpisode,
    )
    if not (run_supports_first_hotel_guest_recreation_growth(run)
            or run_supports_first_hotel_staff_recreation(run)):
        return ()
    from world.v3.recreation_pressure import (
        THRESHOLD, effective_recreation, grow_recreation,
    )
    sleep_intervals = {
        person_id: (started_at, wake_due_at)
        for person_id, started_at, wake_due_at in V3SleepEpisode.objects.filter(
            run=run, status=V3SleepEpisode.Status.SLEEPING,
            sleep_started_at__lt=to_at, wake_due_at__gt=from_at,
        ).values_list("person_id", "sleep_started_at", "wake_due_at")
    }
    working_staff_ids = set(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING, cook__isnull=False,
    ).values_list("cook_id", flat=True))
    working_staff_ids.update(V3CookReturnJourney.objects.filter(
        run=run, status=V3CookReturnJourney.Status.TRAVELLING,
    ).values_list("cook_id", flat=True))
    working_staff_ids.update(V3ReceptionistReturnJourney.objects.filter(
        run=run, status=V3ReceptionistReturnJourney.Status.TRAVELLING,
    ).values_list("receptionist_id", flat=True))
    working_staff_ids.update(V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.TRAVELLING,
                            V3GuestCheckIn.Status.SERVICING),
        receptionist__isnull=False,
    ).values_list("receptionist_id", flat=True))
    working_staff_ids.update(V3HousekeepingVisit.objects.filter(
        run=run, status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                            V3HousekeepingVisit.Status.ACCESS_PENDING,
                            V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                            V3HousekeepingVisit.Status.CLEANING,
                            V3HousekeepingVisit.Status.EXITING,
                            V3HousekeepingVisit.Status.DND_EXITING),
    ).values_list("housekeeper_id", flat=True))
    reached = []
    for person in Person.objects.select_for_update().filter(
            run=run, role__in=(Person.Role.GUEST, Person.Role.STAFF),
            recreation_growth_per_hour__isnull=False,
    ).order_by("code"):
        if (person.role == Person.Role.STAFF
                and (not run_supports_first_hotel_staff_recreation(run)
                     or person.pk in working_staff_ids)):
            continue
        sleep_interval = sleep_intervals.get(person.pk)
        asleep_seconds = 0
        if sleep_interval is not None:
            sleep_started_at, wake_due_at = sleep_interval
            asleep_seconds = max(
                0, min(to_at, wake_due_at) - max(from_at, sleep_started_at),
            )
        awake_seconds = to_at - from_at - asleep_seconds
        if awake_seconds <= 0:
            continue
        previous = effective_recreation(
            person.recreation, person.recreation_growth_remainder,
        )
        person.recreation, person.recreation_growth_remainder = grow_recreation(
            person.recreation, person.recreation_growth_remainder,
            person.recreation_growth_per_hour, awake_seconds,
        )
        current = effective_recreation(
            person.recreation, person.recreation_growth_remainder,
        )
        person.save(update_fields=["recreation", "recreation_growth_remainder"])
        if previous < THRESHOLD <= current:
            from world.v3.events import append_event

            event_kind = ("v3.guest.recreation_pressure_reached"
                          if person.role == Person.Role.GUEST
                          else "v3.staff.recreation_pressure_reached")
            event = append_event(
                run, event_kind, at=to_at,
                person_id=person.pk, actors=(person.code,),
                location_id=person.location_id,
                payload={
                    "pressure": "recreation",
                    "previous_value": str(previous),
                    "current_value": str(current),
                    "growth_per_hour": str(person.recreation_growth_per_hour),
                    "awake_seconds": awake_seconds,
                },
            )
            reached.append(person.pk)
    return tuple(reached)


def _grow_person_fatigue(run: Run, elapsed_seconds: int, boundary_at: int) -> None:
    """Apply each awake profiled person's fatigue growth at the committed clock."""
    if elapsed_seconds <= 0:
        return
    sleeping_ids = set(run.v3_sleep_episodes.filter(status="sleeping")
                       .values_list("person_id", flat=True))
    people = Person.objects.select_for_update().filter(
        run=run, fatigue_growth_per_hour__isnull=False,
    )
    for person in people.iterator():
        if person.pk in sleeping_ids:
            continue
        from world.v3.sleep import grow_fatigue
        person.fatigue, person.fatigue_growth_remainder = grow_fatigue(
            person.fatigue, person.fatigue_growth_remainder,
            person.fatigue_growth_per_hour, elapsed_seconds,
        )
        fields = ["fatigue", "fatigue_growth_remainder"]
        state = dict(person.pressure_deferrals or {})
        deferral = state.get("fatigue")
        if (deferral is not None and deferral.get("review_at") is not None
                and deferral["review_at"] <= boundary_at):
            state["fatigue"] = {"review_at": None,
                                "repeat_count": int(deferral.get("repeat_count", 0))}
            person.pressure_deferrals = state
            fields.append("pressure_deferrals")
        person.save(update_fields=fields)


def _grow_person_thirst(run: Run, elapsed_seconds: int) -> None:
    """Apply enabled version-2 thirst growth once, including during sleep."""
    if elapsed_seconds <= 0:
        return
    people = Person.objects.select_for_update().filter(
        run=run, thirst_growth_per_hour__isnull=False,
    )
    for person in people.iterator():
        if person.thirst_growth_remainder is None:
            raise ValueError("hydration-enabled person is missing its thirst remainder")
        person.thirst, person.thirst_growth_remainder = grow_thirst(
            person.thirst, person.thirst_growth_remainder, elapsed_seconds,
            growth_per_hour=person.thirst_growth_per_hour,
        )
        person.save(update_fields=["thirst", "thirst_growth_remainder"])
