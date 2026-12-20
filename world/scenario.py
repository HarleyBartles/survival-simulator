"""Seeded storm-hotel scenario and its no-Jev SimPy bootstrap."""

import random
import secrets
from hashlib import sha256

from django.db import transaction
from faker import Faker

from world.bootstrap import EVENT as BOOTSTRAP_EVENT, simulate_bootstrap_day
from world.capacity_study import CAPACITY_STUDY_SCENARIO, validate_capacity_study_roster
from world.codex import (ActivityName, DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                         StaffJobName)
from world.models import (Connection, Evidence, Location, MealCookSlot, Person, RestaurantTable,
                          Run, StaffRoomSleepingPlace, StaffTask, WorldEvent)
from world.meal_capacity import (normalize_meal_preparation_seconds,
                                 normalize_meal_slot_capacity)
from world.map_layout import doorway_between, grid_capacity
from world.hotel_layout_specs import build_hotel_layout_specs
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER, DecisionProviderCode
from world.room_inventory import (STAFF_ROOM_COUNT_VALUES, ROOMS_PER_FLOOR as ROOM_SLOTS_PER_FLOOR,
                                  make_exact_room_slots, make_room_inventory,
                                  make_staff_room_inventory)
from world.restaurant_tables import (DEFAULT_RESTAURANT_TABLE_CAPACITIES,
                                     restaurant_table_definitions)
from world.scenario_contract import (BOOTSTRAP_RULESET_ID, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
                                    LIVE_START,
                                    DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                    GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     RECEPTION_SERVICE_CAPACITY_VALUES,
                                    STORM_START, STORM_START_EVENT_KEY as STORM_START_EVENT_KEY,
                                    ScenarioName)
from world.run_schedule import resolve_run_schedule
from world.scenario_catalog import SCENARIO_NAMES, resolve_scenario
from world.scenarios.manifest import scenario_manifest_for_preset
from world.people.roster_validation import StaffRosterEntry, analyze_staff_roster
from world.scenario_bootstrap_events import (
    _BOOTSTRAP_EVENT_REFERENCE_FIELDS as _BOOTSTRAP_EVENT_REFERENCE_FIELDS,
    _event,
    _merge_capacity_study_bootstrap_lanes,
    _ordered_event_specs,
    _remap_bootstrap_event_key_reference as _remap_bootstrap_event_key_reference,
    _remap_bootstrap_event_references as _remap_bootstrap_event_references,
)
from world.scenarios.bootstrap_inputs import build_scenario_bootstrap_inputs
from world.scenarios.initial_world_facts import build_initial_world_fact_specs
from world.scenario_rosters import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                                    MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                                    MANAGEMENT_COVERAGE_PERSON_COUNT,
                                    MANAGEMENT_COVERAGE_SCENARIOS, MINIMUM_PERSON_COUNT,
                                    STAFF_COUNT, STAFF_ROSTER, StaffRosterMember,
                                    staff_roster_for_scenario, validate_staff_roster)


START_TIME = LIVE_START
STORM_TIME = STORM_START
MAX_SUPPORTED_PERSON_COUNT = 112
ROOMS_PER_GUEST_FLOOR = ROOM_SLOTS_PER_FLOOR
BEDROOM_SLEEPING_CAPACITY = 3
BEDROOM_OCCUPANT_CAPACITY = 6
STORM_HOTEL_SCENARIO = ScenarioName.STORM_HOTEL.value
INJECTED_BREAKFAST_REPORT_SCENARIO = ScenarioName.INJECTED_BREAKFAST_REPORT.value
INJECTED_RECEPTION_INQUIRY_SCENARIO = ScenarioName.INJECTED_RECEPTION_INQUIRY.value
INJECTED_LOCKED_RESTAURANT_ENTRANCE_SCENARIO = ScenarioName.INJECTED_LOCKED_RESTAURANT_ENTRANCE.value
INJECTED_LOCKED_RECEPTION_DOOR_SCENARIO = ScenarioName.INJECTED_LOCKED_RECEPTION_DOOR.value
RATIO_STAFFED_HOTEL_SCENARIO = ScenarioName.RATIO_STAFFED_HOTEL.value

def _scenario_rng(seed, namespace):
    digest = sha256(f"survival-simulator:storm-hotel:{namespace}:v1:{seed}".encode("ascii")).digest()
    return random.Random(int.from_bytes(digest, byteorder="big"))


def validate_scenario_population(scenario, person_count):
    if type(person_count) is not int or not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT:
        raise ValueError(
            f"person_count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
        )
    if scenario in MANAGEMENT_COVERAGE_SCENARIOS and person_count != MANAGEMENT_COVERAGE_PERSON_COUNT:
        raise ValueError("management coverage scenarios require exactly 112 people")

_RATIO_STAFF_POSTS = {
    StaffJobName.HOTEL_MANAGER: "manager-office",
    StaffJobName.DEPUTY_MANAGER: "manager-office",
    StaffJobName.RECEPTIONIST: "reception",
    StaffJobName.HOUSEKEEPER: "corridor-f0",
    StaffJobName.SECURITY_OFFICER: "security-post",
    StaffJobName.HEAD_CHEF: "kitchen",
    StaffJobName.COOK: "kitchen",
    StaffJobName.RESTAURANT_BAR_ATTENDANT: "restaurant",
    StaffJobName.MAINTENANCE_TECHNICIAN: "corridor-f0",
    StaffJobName.FIRST_AID_ATTENDANT: "lobby",
}


def _ratio_roster_members(staff_roster, schedule):
    if not isinstance(staff_roster, list) or not staff_roster:
        raise ValueError("staff_roster must be a nonempty typed staff roster")
    if any(not isinstance(member, StaffRosterEntry) for member in staff_roster):
        raise ValueError("staff_roster entries must use the typed roster contract")
    analysis = analyze_staff_roster(staff_roster, schedule)
    if analysis.structural_errors:
        raise ValueError("staff_roster has structural errors: " + "; ".join(
            error.message for error in analysis.structural_errors
        ))
    return [
        StaffRosterMember(
            code=member.code, job_code=member.job_code, schedule_code=member.schedule_code,
            gender="", post_code=_RATIO_STAFF_POSTS[member.job_code],
            supervisor_code=member.supervisor_code,
        )
        for member in staff_roster
    ], analysis


def _supervisor_first_roster(roster):
    pending = list(roster)
    placed = set()
    ordered = []
    while pending:
        next_member = next((member for member in pending
                            if member.supervisor_code is None
                            or member.supervisor_code in placed), None)
        if next_member is None:
            raise ValueError("staff supervisor graph cannot be ordered")
        pending.remove(next_member)
        ordered.append(next_member)
        placed.add(next_member.code)
    return ordered


@transaction.atomic
def create_storm_hotel_run(*, person_count=12, guest_count=None, seed=None, provider=None,
                           meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
                           meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
                           guest_room_cleaning_seconds=DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                           reception_service_capacity=DEFAULT_RECEPTION_SERVICE_CAPACITY,
                           restaurant_table_capacities=DEFAULT_RESTAURANT_TABLE_CAPACITIES,
                           scenario=STORM_HOTEL_SCENARIO, schedule=None,
                           observation_end_seconds=None, staff_room_count=None,
                           staff_room_offer_response_seconds=DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                           staff_room_time_sharing_enabled=False, staff_roster=None):
    scenario_preset = resolve_scenario(scenario)
    if scenario_preset is None:
        raise ValueError("scenario must be one of the supported storm-hotel variants")
    ratio_scenario = scenario == RATIO_STAFFED_HOTEL_SCENARIO
    capacity_study_scenario = scenario == CAPACITY_STUDY_SCENARIO
    selected_guest_count = None
    if ratio_scenario:
        if guest_count is not None:
            raise ValueError("guest_count is derived from staff_roster for ratio runs")
        if person_count is not None:
            raise ValueError("person_count is derived from staff_roster for ratio runs")
        roster, roster_analysis = _ratio_roster_members(staff_roster, schedule)
        person_count = roster_analysis.total_count
    elif capacity_study_scenario:
        if person_count is not None:
            raise ValueError("person_count cannot be supplied for capacity_study")
        resolved_schedule = resolve_run_schedule(schedule)
        typed_roster = validate_capacity_study_roster(
            staff_roster, guest_count=guest_count, schedule=resolved_schedule,
            population_limit=MAX_SUPPORTED_PERSON_COUNT,
        )
        roster = _supervisor_first_roster([
            StaffRosterMember(
                code=member.code, job_code=member.job_code, schedule_code=member.schedule_code,
                gender="", post_code=_RATIO_STAFF_POSTS[member.job_code],
                supervisor_code=member.supervisor_code,
            )
            for member in typed_roster
        ])
        selected_guest_count = guest_count
        person_count = guest_count + len(roster)
        roster_analysis = None
    else:
        if guest_count is not None:
            raise ValueError("guest_count is supported only for capacity_study")
        if staff_roster is not None:
            raise ValueError("staff_roster is supported only for ratio_staffed_hotel")
        roster = staff_roster_for_scenario(scenario)
        validate_staff_roster(roster)
        validate_scenario_population(scenario, person_count)
        roster_analysis = None
    if ratio_scenario and staff_room_count is None:
        staff_room_count = (len(roster) + 2) // 3
    elif staff_room_count is None:
        staff_room_count = 0
    if type(staff_room_count) is not int or staff_room_count < 0:
        raise ValueError("staff_room_count must be a nonnegative integer")
    if ratio_scenario:
        max_staff_rooms = max(
            (validator.limit_value for validator in Run._meta.get_field("staff_room_count").validators
             if hasattr(validator, "limit_value")),
            default=32767,
        )
        if staff_room_count > max_staff_rooms:
            raise ValueError(f"staff_room_count exceeds the stored field maximum {max_staff_rooms}")
    elif staff_room_count not in STAFF_ROOM_COUNT_VALUES:
        raise ValueError("staff_room_count must be 0 or 6")
    if staff_room_count and not ratio_scenario and scenario not in MANAGEMENT_COVERAGE_SCENARIOS:
        raise ValueError("staff_room_count=6 requires a management coverage scenario")
    if type(staff_room_time_sharing_enabled) is not bool:
        raise ValueError("staff_room_time_sharing_enabled must be a boolean")
    if ratio_scenario and staff_room_time_sharing_enabled:
        raise ValueError("staff room time-sharing is unsupported for ratio_staffed_hotel")
    if staff_room_time_sharing_enabled and (
            staff_room_count != 6 or scenario not in MANAGEMENT_COVERAGE_SCENARIOS):
        raise ValueError("staff room time-sharing requires a six-room management coverage scenario")
    if seed is None:
        seed = secrets.randbits(31)
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("seed must be an integer from 0 through 2147483647")
    if provider is None:
        provider = DEFAULT_DECISION_PROVIDER.value
    if not isinstance(provider, str):
        raise ValueError("provider must be selected from the decision provider catalog")
    try:
        provider = DecisionProviderCode(provider).value
    except ValueError:
        raise ValueError("provider must be selected from the decision provider catalog") from None
    if provider not in {code.value for code in DECISION_PROVIDER_CATALOG}:
        raise ValueError("provider must be selected from the decision provider catalog")
    meal_slot_capacity = normalize_meal_slot_capacity(meal_slot_capacity)
    meal_preparation_seconds = normalize_meal_preparation_seconds(meal_preparation_seconds)
    if (type(guest_room_cleaning_seconds) is not int
            or guest_room_cleaning_seconds not in GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS):
        raise ValueError("guest_room_cleaning_seconds must be a supported cleaning duration")
    if (type(reception_service_capacity) is not int
            or reception_service_capacity not in RECEPTION_SERVICE_CAPACITY_VALUES):
        raise ValueError("reception_service_capacity must be one of the supported values: 1 or 2")
    resolved_schedule = resolve_run_schedule(schedule)
    if (type(staff_room_offer_response_seconds) is not int
            or staff_room_offer_response_seconds <= 0):
        raise ValueError("staff_room_offer_response_seconds must be a positive integer")
    if (observation_end_seconds is not None
            and (type(observation_end_seconds) is not int or observation_end_seconds <= LIVE_START)):
        raise ValueError("observation_end_seconds must be an integer later than the 18:00 live start")
    restaurant_tables = restaurant_table_definitions(restaurant_table_capacities)
    run = Run.objects.create(scenario=scenario,
                             scenario_manifest=scenario_manifest_for_preset(scenario_preset),
                             seed=seed, provider=provider,
                             guest_count=selected_guest_count,
                             meal_slot_capacity=meal_slot_capacity,
                             meal_preparation_seconds=meal_preparation_seconds,
                             guest_room_cleaning_seconds=guest_room_cleaning_seconds,
                             reception_service_capacity=reception_service_capacity,
                             schedule=resolved_schedule.model_dump(mode="json"),
                             observation_end_seconds=observation_end_seconds,
                             staff_room_count=staff_room_count,
                             staff_room_time_sharing_enabled=staff_room_time_sharing_enabled,
                             staff_room_offer_response_seconds=staff_room_offer_response_seconds,
                             simulation_time=START_TIME,
                             bootstrap_ruleset=(CAPACITY_STUDY_BOOTSTRAP_RULESET_ID
                                                if capacity_study_scenario
                                                else BOOTSTRAP_RULESET_ID))
    RestaurantTable.objects.bulk_create([
        RestaurantTable(run=run, code=table.code, seat_capacity=table.seat_capacity)
        for table in restaurant_tables
    ])
    restaurant_seat_capacity = sum(table.seat_capacity for table in restaurant_tables)
    party_rng = _scenario_rng(seed, "party-sizes")
    route_rng = _scenario_rng(seed, "route-durations")
    profile_rng = _scenario_rng(seed, "person-profiles")
    fake = Faker("en_US")
    name_seed = int.from_bytes(sha256(
        f"survival-simulator:storm-hotel:names:v1:{seed}".encode("ascii")
    ).digest(), byteorder="big")
    fake.seed_instance(name_seed)

    guest_count = (roster_analysis.guest_count if ratio_scenario
                   else selected_guest_count if capacity_study_scenario
                   else person_count - len(roster))
    parties = []
    remaining = guest_count
    while remaining:
        size = min(remaining, party_rng.choices([1, 2, 3], [5, 4, 1])[0])
        party_code = f"party-{len(parties) + 1:03}"
        surname = fake.last_name()
        while any(party["surname"] == surname for party in parties):
            surname = f"{fake.last_name()}-{len(parties) + 1}"
        parties.append({"code": party_code, "surname": surname, "size": size})
        remaining -= size
    if ratio_scenario:
        exact_slots = make_exact_room_slots(
            party_codes=[party["code"] for party in parties], staff_room_count=staff_room_count,
        )
        room_specs = [(slot.floor, slot.position, slot.party_code,
                       slot.room_kind == "staff-bedroom") for slot in exact_slots]
    else:
        legacy_inventory = make_room_inventory(
            party_codes=[party["code"] for party in parties],
            rooms_per_floor=ROOMS_PER_GUEST_FLOOR,
            seed=seed,
        )
        room_specs = [(floor, position, party_code, False)
                      for floor, position, party_code in legacy_inventory]
    guest_floor_count = max(floor for floor, _, _, _ in room_specs)
    if guest_floor_count > 32767:
        raise ValueError("generated floor count exceeds the stored Location.floor maximum 32767")
    party_by_code = {party["code"]: party for party in parties}

    staff_room_specs = ()
    if not ratio_scenario and staff_room_count:
        staff_room_specs = make_staff_room_inventory(
            guest_floor_count=guest_floor_count, staff_room_count=staff_room_count,
        )
    room_route_durations = [25 + route_rng.randrange(20) for _ in room_specs]
    layout_specs = build_hotel_layout_specs(
        guest_floor_count=guest_floor_count,
        restaurant_seat_capacity=restaurant_seat_capacity,
        injected_breakfast_report=scenario == INJECTED_BREAKFAST_REPORT_SCENARIO,
        room_specs=room_specs,
        room_route_durations=room_route_durations,
        staff_room_specs=staff_room_specs,
        rooms_per_guest_floor=ROOMS_PER_GUEST_FLOOR,
        bedroom_occupant_capacity=BEDROOM_OCCUPANT_CAPACITY,
        bedroom_sleeping_capacity=BEDROOM_SLEEPING_CAPACITY,
        sleep_activity=ActivityName.SLEEP.value,
        drink_water_activity=ActivityName.DRINK_WATER.value,
        rest_activity="rest",
    )

    locations = {}
    for location_spec in layout_specs["base_locations"]:
        locations[location_spec["code"]] = Location.objects.create(
            run=run, **location_spec["fields"],
        )

    for room_spec in layout_specs["room_locations"]:
        fields = room_spec["fields"]
        room_code = room_spec["code"]
        if grid_capacity(fields["map_geometry"]) < fields["occupant_capacity"]:
            raise ValueError("A guest room footprint is too small for its physical occupancy")
        locations[room_code] = Location.objects.create(run=run, **fields)
        party = party_by_code.get(fields["party_code"])
        if party:
            if party["size"] > fields["sleeping_capacity"]:
                raise ValueError("A guest party is larger than the bedroom sleeping capacity")
            party["room"] = room_code

    for floor, geometry in layout_specs["corridor_geometry_updates"]:
        corridor = locations[f"corridor-f{floor}"]
        corridor.map_geometry = geometry
        corridor.x = geometry["x"] + geometry["width"] / 2
        corridor.occupant_capacity = min(corridor.occupant_capacity, grid_capacity(geometry))
        corridor.save(update_fields=["map_geometry", "x", "occupant_capacity"])

    for location_spec in layout_specs["staff_floor_locations"]:
        locations[location_spec["code"]] = Location.objects.create(
            run=run, **location_spec["fields"],
        )

    if staff_room_time_sharing_enabled:
        StaffRoomSleepingPlace.objects.bulk_create([
            StaffRoomSleepingPlace(run=run, room=room, ordinal=ordinal)
            for room in Location.objects.filter(run=run, designated_staff_bedroom=True).order_by("code")
            for ordinal in range(1, (room.sleeping_capacity or 0) + 1)
        ])

    if any(location.occupant_capacity > grid_capacity(location.map_geometry)
           for location in locations.values()):
        raise ValueError("A hotel space footprint is too small for its declared physical occupancy")

    for origin, destination, duration in layout_specs["connections"]:
        door = doorway_between(locations[origin].map_geometry, locations[destination].map_geometry)
        Connection.objects.create(run=run, origin=locations[origin], destination=locations[destination],
                                  travel_seconds=duration, door=door)
        Connection.objects.create(run=run, origin=locations[destination], destination=locations[origin],
                                  travel_seconds=duration, door=door)

    public_locations = {"food": ["restaurant"], "recreation": ["lounge"]}
    bootstrap_inputs = build_scenario_bootstrap_inputs(
        parties=parties,
        profile_roster=_supervisor_first_roster(roster) if ratio_scenario else roster,
        locations=locations,
        layout_connections=layout_specs["connections"],
        profile_rng=profile_rng,
        fake=fake,
        seed=seed,
        ratio_scenario=ratio_scenario,
        capacity_study_scenario=capacity_study_scenario,
        public_locations=public_locations,
        meal_window_items=resolved_schedule.meal_windows.items(),
    )
    profiles = bootstrap_inputs["profiles"]
    profile_inputs = bootstrap_inputs["profile_inputs"]
    bootstrap_locations = bootstrap_inputs["bootstrap_locations"]
    bootstrap_connections = bootstrap_inputs["bootstrap_connections"]
    meal_windows = bootstrap_inputs["meal_windows"]

    def simulate_bootstrap(profiles_to_bootstrap):
        return simulate_bootstrap_day(
            profiles_to_bootstrap, bootstrap_locations, bootstrap_connections, seed,
            meal_slot_capacity=meal_slot_capacity,
            meal_preparation_seconds=meal_preparation_seconds,
            meal_windows=meal_windows,
        )

    if capacity_study_scenario:
        guest_bootstrap = simulate_bootstrap([
            profile for profile in profile_inputs if profile["role"] == Person.Role.GUEST
        ])
        staff_bootstrap = simulate_bootstrap([
            profile for profile in profile_inputs if profile["role"] == Person.Role.STAFF
        ])
        bootstrap, bootstrap_event_key_maps = _merge_capacity_study_bootstrap_lanes(
            guest_bootstrap, staff_bootstrap)
    else:
        bootstrap = simulate_bootstrap(profile_inputs)
        bootstrap_event_key_maps = None

    people_by_code = {}
    for profile in profiles:
        state = bootstrap["people"][profile["code"]]
        supervisor = people_by_code.get(profile.get("supervisor_code"))
        people_by_code[profile["code"]] = Person.objects.create(
            run=run, code=profile["code"], party_code=profile["party_code"], name=profile["name"],
            role=profile["role"], job_code=profile["job_code"], supervisor=supervisor, age=profile["age"],
            staff_schedule_code=profile.get("schedule_code"),
            gender=profile["gender"], location=locations[state["location_code"]],
            known_location_codes=profile["known_location_codes"],
            conditions=state["conditions"], hunger=state["needs"]["hunger"],
            thirst=state["needs"]["thirst"], fatigue=state["needs"]["fatigue"],
            recreation=state["needs"]["recreation"], perceived_danger=state["needs"]["danger"],
            traits=profile["traits"], intention=state.get("intention") or "",
        )
    MealCookSlot.objects.bulk_create([
        MealCookSlot(run=run, cook=person, slot_number=slot_number)
        for person in people_by_code.values() if person.job_code == StaffJobName.COOK.value
        for slot_number in range(1, run.meal_slot_capacity + 1)
    ])

    event_specs, evidence_specs, task_specs = build_initial_world_fact_specs(
        bootstrap_events=bootstrap["events"], bootstrap_event_key_maps=bootstrap_event_key_maps,
        people_by_code=people_by_code, locations=locations, resolved_schedule=resolved_schedule,
        bootstrap_ruleset=run.bootstrap_ruleset, ratio_scenario=ratio_scenario,
        start_time=START_TIME, storm_time=STORM_TIME,
    )
    event_specs = _ordered_event_specs(event_specs)
    sequence_by_key = {item["key"]: sequence for sequence, item in enumerate(event_specs, start=1)}
    if bootstrap_event_key_maps is not None:
        mapped_bootstrap_keys = {
            key for lane_key_map in bootstrap_event_key_maps.values()
            for key in lane_key_map.values()
        }
        if not mapped_bootstrap_keys.issubset(sequence_by_key):
            raise ValueError("Capacity-study bootstrap event-key map is incomplete after merge")
    WorldEvent.objects.bulk_create([_event(run, item, sequence_by_key, locations) for item in event_specs])
    coverage_sequence = max(
        item.sequence for item in run.events.filter(simulation_time=START_TIME)
    )
    run.history_contract_version = 1
    run.history_coverage_from = START_TIME
    run.history_coverage_through = START_TIME
    run.history_coverage_through_sequence = coverage_sequence
    run.save(update_fields=["history_contract_version", "history_coverage_from",
                            "history_coverage_through", "history_coverage_through_sequence"])
    persisted_events = {event.sequence: event for event in run.events.all()}
    event_by_key = {key: persisted_events[sequence] for key, sequence in sequence_by_key.items()}
    StaffTask.objects.bulk_create([
        StaffTask(run=run, code=item["code"], template_code=item["template_code"], status=item["status"],
                  target=locations[item["target"]], available_at=item["available_at"],
                  expires_at=item["expires_at"],
                  causal_event=event_by_key.get(item["event_key"]))
        for item in task_specs
    ])
    Evidence.objects.bulk_create([
        Evidence(run=run, owner=item["owner"], event=event_by_key[item["event_key"]],
                 subject_kind=item["subject_kind"], subject_code=item["subject_code"],
                 predicate=item["predicate"], value=item["value"], kind=item["kind"],
                 source=item["source"], learned_at=item["learned_at"], effective_at=item["effective_at"])
        for item in evidence_specs
    ])
    return run
