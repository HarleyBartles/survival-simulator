"""Seeded storm-hotel scenario and its no-Jev SimPy bootstrap."""

from copy import deepcopy
import random
import secrets
from collections import defaultdict
from hashlib import sha256
from heapq import heappop, heappush
from dataclasses import dataclass, replace

from django.db import transaction
from faker import Faker

from world.bootstrap import EVENT as BOOTSTRAP_EVENT, simulate_bootstrap_day
from world.capacity_study import CAPACITY_STUDY_SCENARIO, validate_capacity_study_roster
from world.codex import (ActivityName, DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY,
                         DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS,
                         ScenarioEventName, PersonHistoryEventName,
                         StaffDutyStateName, StaffJobName, StaffScheduleName,
                         PartyMealEventName,
                         TraitName,
                         STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         StaffWorkEventName,
                         StaffWorkCreationModeName,
                         STAFF_JOB_DEFINITIONS, STAFF_WORK_DEFINITIONS, StaffWorkStatusName,
                         StaffWorkTargetScopeName, staff_duty_context)
from world.models import (Connection, Evidence, Location, MealCookSlot, Person, RestaurantTable,
                          Run, StaffRoomSleepingPlace, StaffTask, WorldEvent)
from world.meal_capacity import (normalize_meal_preparation_seconds,
                                 normalize_meal_slot_capacity, seeded_cooking_skill)
from world.map_layout import doorway_between, grid_capacity
from world.knowledge import EvidenceKind, EvidencePredicate
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER, DecisionProviderCode
from world.room_inventory import (STAFF_ROOM_COUNT_VALUES, ROOMS_PER_FLOOR as ROOM_SLOTS_PER_FLOOR,
                                  make_exact_room_slots, make_room_inventory,
                                  make_staff_room_inventory)
from world.restaurant_tables import (DEFAULT_RESTAURANT_TABLE_CAPACITIES,
                                     restaurant_table_definitions)
from world.scenario_contract import (BOOTSTRAP_RULESET_ID, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
                                    LIVE_START, STAFF_SERVICE_COVERAGE_WINDOWS,
                                    DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                    GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     RECEPTION_SERVICE_CAPACITY_VALUES,
                                    STORM_START, STORM_START_EVENT_KEY, ScenarioName)
from world.run_schedule import resolve_run_schedule
from world.scenario_catalog import SCENARIO_NAMES, resolve_scenario
from world.scenario_manifest import scenario_manifest_for_preset
from world.roster_validation import StaffRosterEntry, analyze_staff_roster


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
MANAGEMENT_COVERAGE_CONTROL_SCENARIO = ScenarioName.MANAGEMENT_COVERAGE_CONTROL.value
MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO = ScenarioName.MANAGEMENT_COVERAGE_EXPERIMENTAL.value
MANAGEMENT_COVERAGE_SCENARIOS = frozenset({MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO})
RATIO_STAFFED_HOTEL_SCENARIO = ScenarioName.RATIO_STAFFED_HOTEL.value
MANAGEMENT_COVERAGE_PERSON_COUNT = 112

_BOOTSTRAP_EVENT_REFERENCE_FIELDS = frozenset({
    "presence_cause_key", "request_id", "activity_started_key", "meal_request_key",
    "preparation_completion_key", "meal_request_keys", "preparation_request_keys",
    "last_meal_reference", "last_water_reference",
})


def _remap_bootstrap_event_references(value, key_map):
    if isinstance(value, dict):
        return {
            key: (_remap_bootstrap_event_key_reference(item, key_map)
                  if key in _BOOTSTRAP_EVENT_REFERENCE_FIELDS
                  else _remap_bootstrap_event_references(item, key_map))
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_remap_bootstrap_event_references(item, key_map) for item in value]
    return value


def _remap_bootstrap_event_key_reference(value, key_map):
    if value is None:
        return None
    if isinstance(value, list):
        return [_remap_bootstrap_event_key_reference(item, key_map) for item in value]
    if isinstance(value, str) and value in key_map.values():
        return value
    if not isinstance(value, str) or value not in key_map:
        raise ValueError(f"Bootstrap reference points to an unmapped event key: {value!r}")
    return key_map[value]


def _merge_capacity_study_bootstrap_lanes(guest_bootstrap, staff_bootstrap):
    if guest_bootstrap["simulation_time"] != staff_bootstrap["simulation_time"]:
        raise ValueError("Capacity-study bootstrap lanes must end at the same simulation time")

    lane_results = {"guest": guest_bootstrap, "staff": staff_bootstrap}
    lane_key_maps = {}
    lane_root_events = {}
    for lane, bootstrap in lane_results.items():
        events = bootstrap["events"]
        keys = [event["key"] for event in events]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Capacity-study {lane} bootstrap event keys must be unique")
        roots = [event for event in events if event["key"] == STORM_START_EVENT_KEY]
        if len(roots) != 1:
            raise ValueError(f"Capacity-study {lane} bootstrap must contain one storm-start event")
        lane_root_events[lane] = roots[0]
        lane_key_maps[lane] = {
            key: (STORM_START_EVENT_KEY if key == STORM_START_EVENT_KEY
                  else f"capacity-study:{lane}:{key}")
            for key in keys
        }

    guest_root = {key: value for key, value in lane_root_events["guest"].items() if key != "key"}
    staff_root = {key: value for key, value in lane_root_events["staff"].items() if key != "key"}
    if guest_root != staff_root:
        raise ValueError("Capacity-study bootstrap lanes disagree on the shared storm-start event")

    guest_people = guest_bootstrap["people"]
    staff_people = staff_bootstrap["people"]
    if set(guest_people).intersection(staff_people):
        raise ValueError("Capacity-study guest and staff bootstrap person codes must be disjoint")
    people = {**guest_people, **staff_people}

    events = [deepcopy(lane_root_events["guest"])]
    for lane, bootstrap in lane_results.items():
        key_map = lane_key_maps[lane]
        for source in bootstrap["events"]:
            if source["key"] == STORM_START_EVENT_KEY:
                continue
            event = deepcopy(source)
            event["key"] = key_map[source["key"]]
            if event.get("causal_key") is not None:
                event["causal_key"] = _remap_bootstrap_event_key_reference(
                    event["causal_key"], key_map)
            event["payload"] = _remap_bootstrap_event_references(event["payload"], key_map)
            events.append(event)

    merged = {
        **guest_bootstrap,
        "people": people,
        "events": events,
    }
    return merged, lane_key_maps


def _scenario_rng(seed, namespace):
    digest = sha256(f"survival-simulator:storm-hotel:{namespace}:v1:{seed}".encode("ascii")).digest()
    return random.Random(int.from_bytes(digest, byteorder="big"))


@dataclass(frozen=True)
class StaffRosterMember:
    code: str
    job_code: StaffJobName
    schedule_code: StaffScheduleName
    gender: str
    post_code: str
    supervisor_code: str | None


STAFF_ROSTER = (
    StaffRosterMember("staff-manager", StaffJobName.HOTEL_MANAGER,
                      StaffScheduleName.DAY_MANAGER, "male", "manager-office", None),
    StaffRosterMember("staff-reception", StaffJobName.RECEPTIONIST,
                      StaffScheduleName.DAY_RECEPTIONIST, "female", "reception", "staff-manager"),
    StaffRosterMember("staff-reception-2", StaffJobName.RECEPTIONIST,
                      StaffScheduleName.OVERNIGHT_RECEPTIONIST, "male", "reception", "staff-manager"),
    StaffRosterMember("staff-housekeeping", StaffJobName.HOUSEKEEPER,
                      StaffScheduleName.DAY_HOUSEKEEPER, "male", "corridor-f0", "staff-manager"),
    StaffRosterMember("staff-security-1", StaffJobName.SECURITY_OFFICER,
                      StaffScheduleName.DAY_SECURITY, "male", "security-post", "staff-manager"),
    StaffRosterMember("staff-security-2", StaffJobName.SECURITY_OFFICER,
                      StaffScheduleName.OVERNIGHT_SECURITY, "female", "lobby", "staff-manager"),
    StaffRosterMember("staff-head-chef", StaffJobName.HEAD_CHEF,
                      StaffScheduleName.DAY_HEAD_CHEF, "female", "kitchen", "staff-manager"),
    StaffRosterMember("staff-cook-1", StaffJobName.COOK,
                      StaffScheduleName.DAY_COOK_EARLY, "male", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-2", StaffJobName.COOK,
                      StaffScheduleName.DAY_COOK_LATE, "female", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-3", StaffJobName.COOK,
                      StaffScheduleName.OVERNIGHT_COOK_EARLY, "male", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-4", StaffJobName.COOK,
                      StaffScheduleName.OVERNIGHT_COOK_LATE, "female", "kitchen", "staff-head-chef"),
)
STAFF_COUNT = len(STAFF_ROSTER)
MINIMUM_PERSON_COUNT = STAFF_COUNT + 1

_DEPUTY_MANAGER = StaffRosterMember(
    "staff-deputy-manager", StaffJobName.DEPUTY_MANAGER,
    StaffScheduleName.OVERNIGHT_DEPUTY, "female", "manager-office", "staff-manager")
_COVERAGE_CONTROL_ROSTER = (*STAFF_ROSTER, _DEPUTY_MANAGER)
_COVERAGE_EXPERIMENTAL_ROSTER = tuple(
    replace(member, schedule_code=StaffScheduleName.COVERAGE_LATE_MANAGER)
    if member.code == "staff-manager" else member
    for member in (*STAFF_ROSTER, replace(
        _DEPUTY_MANAGER, schedule_code=StaffScheduleName.COVERAGE_LATE_DEPUTY))
)
_SCENARIO_STAFF_ROSTERS = {
    MANAGEMENT_COVERAGE_CONTROL_SCENARIO: _COVERAGE_CONTROL_ROSTER,
    MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO: _COVERAGE_EXPERIMENTAL_ROSTER,
}


def staff_roster_for_scenario(scenario):
    return _SCENARIO_STAFF_ROSTERS.get(scenario, STAFF_ROSTER)


def validate_scenario_population(scenario, person_count):
    if type(person_count) is not int or not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT:
        raise ValueError(
            f"person_count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
        )
    if scenario in MANAGEMENT_COVERAGE_SCENARIOS and person_count != MANAGEMENT_COVERAGE_PERSON_COUNT:
        raise ValueError("management coverage scenarios require exactly 112 people")


def validate_staff_roster(roster=STAFF_ROSTER):
    by_code = {member.code: member for member in roster}
    if len(by_code) != len(roster):
        raise ValueError("staff roster person codes must be unique")
    if any(member.job_code not in STAFF_JOB_DEFINITIONS for member in roster):
        raise ValueError("staff roster contains an unknown job code")
    if any(member.schedule_code not in STAFF_SCHEDULE_DEFINITIONS for member in roster):
        raise ValueError("staff roster contains an unknown schedule code")
    if len({member.schedule_code for member in roster}) != len(roster):
        raise ValueError("each staff member must have a person-specific schedule code")
    for member in roster:
        if STAFF_SCHEDULE_DEFINITIONS[member.schedule_code].job_code != member.job_code:
            raise ValueError(f"staff schedule does not match the job for {member.code}")
    managers = [member for member in roster if member.job_code == StaffJobName.HOTEL_MANAGER]
    if len(managers) != 1 or managers[0].supervisor_code is not None:
        raise ValueError("staff roster must have one unsupervised hotel manager")
    for member in roster:
        if member is managers[0]:
            continue
        supervisor = by_code.get(member.supervisor_code)
        if supervisor is None:
            raise ValueError(f"staff supervisor is missing for {member.code}")
        if member.supervisor_code == member.code:
            raise ValueError(f"staff member cannot supervise themself: {member.code}")
    for member in roster:
        seen = set()
        current = member
        while current.supervisor_code is not None:
            if current.code in seen:
                raise ValueError("staff reporting graph cannot contain a cycle")
            seen.add(current.code)
            current = by_code.get(current.supervisor_code)
            if current is None:
                raise ValueError("staff supervisor is missing from the roster")


    for member in roster:
        if member is managers[0]:
            continue
        supervisor = by_code[member.supervisor_code]
        expected_supervisor = (StaffJobName.HEAD_CHEF if member.job_code == StaffJobName.COOK
                               else StaffJobName.HOTEL_MANAGER)
        if supervisor.job_code != expected_supervisor:
            raise ValueError(f"invalid direct supervisor for {member.code}")
    for _, (window_start, window_end) in STAFF_SERVICE_COVERAGE_WINDOWS:
        on_shift_cooks = []
        for member in roster:
            definition = STAFF_SCHEDULE_DEFINITIONS[member.schedule_code]
            if member.job_code != StaffJobName.COOK:
                continue
            shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
            shift_covers_window = (shift.start_seconds < shift.end_seconds
                                   and shift.start_seconds <= window_start
                                   and shift.end_seconds >= window_end)
            shift_covers_window |= (shift.start_seconds > shift.end_seconds
                                    and (window_start >= shift.start_seconds
                                         or window_end <= shift.end_seconds))
            break_overlaps_window = (definition.break_start_seconds < window_end
                                     and definition.break_end_seconds > window_start)
            if shift_covers_window and not break_overlaps_window:
                on_shift_cooks.append(member)
        if not on_shift_cooks:
            raise ValueError("staff schedules leave a meal-service window without an available cook")
    return roster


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


def _event(run, spec, sequence_by_key, locations):
    payload = dict(spec["payload"])
    presence_cause_key = payload.pop("presence_cause_key", None)
    if presence_cause_key is not None:
        payload["presence_cause_event_sequence"] = sequence_by_key[presence_cause_key]
    for key_name, sequence_name in (
            ("request_id", "request_event_sequence"),
            ("activity_started_key", "activity_started_event_sequence"),
            ("meal_request_key", "meal_request_event_sequence"),
            ("preparation_completion_key", "preparation_completion_event_sequence")):
        event_key = payload.pop(key_name, None)
        if event_key is not None:
            payload[sequence_name] = sequence_by_key[event_key]
    for key_name, sequence_name in (
            ("meal_request_keys", "meal_request_event_sequences"),
            ("preparation_request_keys", "preparation_request_event_sequences")):
        event_keys = payload.pop(key_name, None)
        if event_keys is not None:
            payload[sequence_name] = [sequence_by_key[event_key] for event_key in event_keys]
    return WorldEvent(
        run=run,
        person=spec.get("person"),
        activity_pk=spec.get("activity_pk"),
        sequence=sequence_by_key[spec["key"]],
        simulation_time=spec["time"],
        kind=spec["kind"],
        actors=spec["actors"],
        location=locations.get(spec.get("location")),
        causal_event_sequence=sequence_by_key.get(spec.get("causal_key")),
        payload=payload,
    )


def _ordered_event_specs(event_specs):
    """Order events by time, preserving causal parents before same-time children."""
    by_key = {item["key"]: item for item in event_specs}
    if len(by_key) != len(event_specs):
        raise ValueError("Bootstrap event keys must be unique")
    for item in event_specs:
        causal_key = item.get("causal_key")
        if causal_key is not None and causal_key not in by_key:
            raise ValueError(f"Bootstrap event {item['key']!r} has unknown cause {causal_key!r}")

    by_time = defaultdict(list)
    for item in event_specs:
        by_time[item["time"]].append(item)

    ordered = []
    event_time = {item["key"]: item["time"] for item in event_specs}
    for item in event_specs:
        causal_key = item.get("causal_key")
        if causal_key is not None and event_time[causal_key] > item["time"]:
            raise ValueError(f"Bootstrap event {item['key']!r} precedes its cause {causal_key!r}")

    for time_at in sorted(by_time):
        group = by_time[time_at]
        group_keys = {item["key"] for item in group}
        remaining = {item["key"]: item for item in group}
        children = defaultdict(list)
        ready = []
        for item in group:
            causal_key = item.get("causal_key")
            if causal_key in group_keys:
                children[causal_key].append(item["key"])
            else:
                heappush(ready, (item.get("priority", 2), item["key"]))
        while ready:
            _, item_key = heappop(ready)
            item = remaining.pop(item_key)
            ordered.append(item)
            for child_key in children[item_key]:
                child = remaining[child_key]
                heappush(ready, (child.get("priority", 2), child_key))
        if remaining:
            raise ValueError(f"Bootstrap events at {time_at} contain a causal cycle")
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

    location_specs = [
        ("lobby", "Lobby", 0, 800, 400, 300, 200, 100, ["read"], {}, ["guest", "staff"], "", "quiet_public"),
        ("reception", "Reception", 0, 850, 250, 200, 150, 20,
         (["read"] if scenario == INJECTED_BREAKFAST_REPORT_SCENARIO else []),
         ({"read": 4} if scenario == INJECTED_BREAKFAST_REPORT_SCENARIO else {}),
         ["guest", "staff"], "", "quiet_public"),
        ("manager-office", "Manager's office", 0, 1050, 250, 220, 150, 8, [], {}, ["staff"], "", "staff_only"),
        ("staff-room", "Staff room", 0, 600, 250, 250, 150, 12,
         ["eat", "read", "watch_tv", "rest", ActivityName.DRINK_WATER.value],
         {"eat": 4, "read": 4, "watch_tv": 4, "rest": 4, ActivityName.DRINK_WATER.value: 12},
         ["staff"], "", "staff_only"),
        ("kitchen", "Kitchen", 0, 600, 0, 250, 250, 24, [ActivityName.DRINK_WATER.value],
         {ActivityName.DRINK_WATER.value: 24},
         ["staff"], "", "staff_only"),
        ("security-post", "Security post", 0, 500, 540, 300, 150, 12, [ActivityName.DRINK_WATER.value],
         {ActivityName.DRINK_WATER.value: 12}, ["staff"], "", "staff_only"),
        ("corridor-f0", "Ground floor corridor", 0, 220, 400, 580, 140, 100, [], {}, ["guest", "staff"], "", "quiet_public"),
        ("restaurant", "Restaurant", 0, 350, 0, 250, 400, 100,
         ["eat", ActivityName.DRINK_WATER.value],
         {"eat": restaurant_seat_capacity, ActivityName.DRINK_WATER.value: 100},
         ["guest", "staff"], "", "dining"),
        ("lounge", "Lounge", 0, 100, 0, 250, 400, 100, ["drink_water", "watch_tv", "play_games", "read"],
         {"drink_water": 100, "watch_tv": 4, "play_games": 4, "read": 4},
         ["guest", "staff"], "", "communal"),
        ("stairs-f0", "Ground floor stairs", 0, 0, 400, 220, 244, 100, [], {}, ["guest", "staff"], "", "quiet_public"),
    ]
    for floor in range(1, guest_floor_count + 1):
        location_specs.extend([
            (f"stairs-f{floor}", f"Floor {floor} stairs", floor, 0, 400, 220, 244, 100, [], {}, ["guest", "staff"], "", "quiet_public"),
            (f"corridor-f{floor}", f"Floor {floor} corridor", floor, 220, 400, 100, 140, 100, [], {}, ["guest", "staff"], "", "quiet_public"),
        ])
    locations = {
        code: Location.objects.create(
            run=run, code=code, name=name, floor=floor, x=x + width / 2, y=y + height / 2,
            map_geometry={"x": x, "y": y, "width": width, "height": height},
            occupant_capacity=occupant_capacity,
            activities=sorted(set(activities)),
            capacities=capacities,
            access_roles=access_roles,
            known_to_roles=[Person.Role.STAFF] if setting == "staff_only" else
            [Person.Role.GUEST, Person.Role.STAFF],
            party_code=party_code, setting=setting)
        for code, name, floor, x, y, width, height, occupant_capacity, activities, capacities,
        access_roles, party_code, setting in location_specs
    }
    edges = [
        ("lobby", "corridor-f0", 45), ("reception", "lobby", 30),
        ("manager-office", "reception", 30), ("staff-room", "reception", 30),
        ("staff-room", "kitchen", 30), ("restaurant", "kitchen", 30),
        ("security-post", "corridor-f0", 35),
        ("corridor-f0", "restaurant", 50), ("corridor-f0", "lounge", 55),
        ("corridor-f0", "stairs-f0", 35),
    ]
    for floor in range(1, guest_floor_count + 1):
        edges.extend([(f"stairs-f{floor - 1}", f"stairs-f{floor}", 75),
                      (f"stairs-f{floor}", f"corridor-f{floor}", 35)])

    room_geometries_by_floor = {floor: [] for floor in range(1, guest_floor_count + 1)}
    for floor, position, party_code, is_staff_bedroom in room_specs:
        room_index = (floor - 1) * ROOMS_PER_GUEST_FLOOR + position
        party = party_by_code.get(party_code)
        room_code = (f"staff-bedroom-{room_index:03}" if is_staff_bedroom
                     else f"room-{room_index:03}")
        column = (position - 1) // 2
        is_upper = (position - 1) % 2 == 0
        room_x = 220 + column * 105
        room_y = 245 if is_upper else 540
        room_geometry = {"x": room_x, "y": room_y, "width": 105, "height": 155}
        occupant_capacity = 2 if is_staff_bedroom else BEDROOM_OCCUPANT_CAPACITY
        sleeping_capacity = 2 if is_staff_bedroom else BEDROOM_SLEEPING_CAPACITY
        if grid_capacity(room_geometry) < occupant_capacity:
            raise ValueError("A guest room footprint is too small for its physical occupancy")
        room_geometries_by_floor[floor].append(room_geometry)
        activities = (["rest", ActivityName.SLEEP.value] if is_staff_bedroom else
                      ["rest", ActivityName.SLEEP.value, "watch_tv", "read",
                       ActivityName.DRINK_WATER.value])
        capacities = ({"rest": sleeping_capacity, ActivityName.SLEEP.value: sleeping_capacity}
                      if is_staff_bedroom else
                      {"rest": sleeping_capacity, ActivityName.SLEEP.value: sleeping_capacity,
                       "watch_tv": sleeping_capacity, "read": sleeping_capacity,
                       ActivityName.DRINK_WATER.value: occupant_capacity})
        locations[room_code] = Location.objects.create(
            run=run, code=room_code,
            name=(f"Staff bedroom {room_index}" if is_staff_bedroom else f"Room {room_index}"),
            floor=floor,
            x=room_x + 52.5, y=room_y + 77.5,
            map_geometry=room_geometry,
            occupant_capacity=occupant_capacity,
            sleeping_capacity=sleeping_capacity,
            activities=activities,
            capacities=capacities,
            designated_staff_bedroom=is_staff_bedroom,
            access_roles=["staff"] if is_staff_bedroom else ["guest", "staff"],
            known_to_roles=[Person.Role.STAFF],
            party_code=party_code or "", setting="private",
        )
        if party:
            if party["size"] > sleeping_capacity:
                raise ValueError("A guest party is larger than the bedroom sleeping capacity")
            party["room"] = room_code
        edges.append((room_code, f"corridor-f{floor}", 25 + route_rng.randrange(20)))

    for floor, room_geometries in room_geometries_by_floor.items():
        corridor = locations[f"corridor-f{floor}"]
        geometry = corridor.map_geometry.copy()
        if room_geometries:
            geometry["width"] = max(item["x"] + item["width"] for item in room_geometries) - geometry["x"]
        corridor.map_geometry = geometry
        corridor.x = geometry["x"] + geometry["width"] / 2
        corridor.occupant_capacity = min(corridor.occupant_capacity, grid_capacity(geometry))
        corridor.save(update_fields=["map_geometry", "x", "occupant_capacity"])

    if not ratio_scenario and staff_room_count:
        staff_rooms = make_staff_room_inventory(
            guest_floor_count=guest_floor_count, staff_room_count=staff_room_count,
        )
        floor = guest_floor_count + 1
        stairs = f"stairs-f{floor}"
        corridor = f"corridor-f{floor}"
        room_width = 105
        corridor_width = ((len(staff_rooms) + 1) // 2) * room_width
        for code, name, x, width, height in (
            (stairs, "Staff floor stairs", 0, 220, 244),
            (corridor, "Staff bedroom corridor", 220, corridor_width, 140),
        ):
            locations[code] = Location.objects.create(
                run=run, code=code, name=name, floor=floor, x=x + width / 2,
                y=400 + height / 2,
                map_geometry={"x": x, "y": 400, "width": width, "height": height},
                occupant_capacity=12, access_roles=["staff"], known_to_roles=["staff"],
                setting="staff_only",
            )
        edges.extend([(f"stairs-f{guest_floor_count}", stairs, 75), (stairs, corridor, 35)])
        for _, position, code in staff_rooms:
            x = 220 + ((position - 1) // 2) * room_width
            y = 245 if position % 2 else 540
            locations[code] = Location.objects.create(
                run=run, code=code, name=f"Staff bedroom {position}", floor=floor,
                x=x + room_width / 2, y=y + 77.5,
                map_geometry={"x": x, "y": y, "width": room_width, "height": 155},
                designated_staff_bedroom=True, sleeping_capacity=2, occupant_capacity=2,
                activities=["rest", "sleep"], capacities={"rest": 2, "sleep": 2},
                access_roles=["staff"], known_to_roles=["staff"], setting="private",
            )
            edges.append((code, corridor, 30))

    if staff_room_time_sharing_enabled:
        StaffRoomSleepingPlace.objects.bulk_create([
            StaffRoomSleepingPlace(run=run, room=room, ordinal=ordinal)
            for room in Location.objects.filter(run=run, designated_staff_bedroom=True).order_by("code")
            for ordinal in range(1, (room.sleeping_capacity or 0) + 1)
        ])

    if any(location.occupant_capacity > grid_capacity(location.map_geometry)
           for location in locations.values()):
        raise ValueError("A hotel space footprint is too small for its declared physical occupancy")

    for origin, destination, duration in edges:
        door = doorway_between(locations[origin].map_geometry, locations[destination].map_geometry)
        Connection.objects.create(run=run, origin=locations[origin], destination=locations[destination],
                                  travel_seconds=duration, door=door)
        Connection.objects.create(run=run, origin=locations[destination], destination=locations[origin],
                                  travel_seconds=duration, door=door)

    public_locations = {"food": ["restaurant"], "recreation": ["lounge"]}
    profiles = []
    guest_number = 1
    for party in parties:
        for _ in range(party["size"]):
            gender = profile_rng.choice(["female", "male", "nonbinary"])
            first_name = (fake.first_name_female() if gender == "female" else
                          fake.first_name_male() if gender == "male" else fake.first_name())
            traits = {name: round(profile_rng.uniform(0.1, 0.95), 3)
                      for name in ("composure", "risk_tolerance", "patience", "social_preference")}
            profiles.append({"code": f"guest-{guest_number:03}", "party_code": party["code"],
                             "name": f"{first_name} {party['surname']}", "role": Person.Role.GUEST,
                             "job_code": None, "supervisor_code": None,
                             "age": profile_rng.randint(18, 78), "gender": gender,
                             "room_code": party["room"], "traits": traits,
                             "known_location_codes": sorted(
                                 {location.code for location in locations.values()
                                  if Person.Role.GUEST in location.known_to_roles}
                                 | {party["room"]}),
                             "bootstrap_public_locations": public_locations})
            guest_number += 1

    profile_roster = _supervisor_first_roster(roster) if ratio_scenario else roster
    for member in profile_roster:
        gender = (profile_rng.choice(["female", "male", "nonbinary"])
                  if ratio_scenario or capacity_study_scenario else member.gender)
        name = (fake.name_female() if gender == "female" else
                fake.name_male() if gender == "male" else fake.name())
        traits = {trait: round(profile_rng.uniform(0.1, 0.95), 3)
                  for trait in ("composure", "risk_tolerance", "patience", "social_preference")}
        if member.job_code == StaffJobName.COOK:
            traits[TraitName.COOKING_SKILL.value] = float(seeded_cooking_skill(seed, member.code))
        profiles.append({"code": member.code, "party_code": "", "name": name, "role": Person.Role.STAFF,
                         "job_code": member.job_code.value, "schedule_code": member.schedule_code.value,
                         "supervisor_code": member.supervisor_code,
                         "age": profile_rng.randint(24, 62), "gender": gender,
                         "post_code": member.post_code, "traits": traits,
                         "known_location_codes": sorted(
                             {location.code for location in locations.values()
                              if Person.Role.STAFF in location.known_to_roles}
                             | {member.post_code}),
                         "bootstrap_public_locations": public_locations})

    profile_inputs = [{**profile, "traits": profile["traits"]} for profile in profiles]
    bootstrap_locations = [
        {"code": location.code, "name": location.name, "activities": location.activities,
         "capacities": location.capacities, "access_roles": location.access_roles,
         "known_to_roles": location.known_to_roles,
         "party_code": location.party_code or None, "setting": location.setting,
         "sleeping_capacity": location.sleeping_capacity}
        for location in locations.values()
    ]
    bootstrap_connections = (
        [{"origin": origin, "destination": destination, "travel_seconds": duration}
         for origin, destination, duration in edges]
        + [{"origin": destination, "destination": origin, "travel_seconds": duration}
           for origin, destination, duration in edges]
    )
    meal_windows = tuple((name.value, (item.start_seconds, item.end_seconds))
                         for name, item in resolved_schedule.meal_windows.items())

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

    event_specs = []
    evidence_specs = []
    for generated in bootstrap["events"]:
        priority = 0 if generated["key"] == STORM_START_EVENT_KEY else 2
        spec = {**generated, "priority": priority}
        event_specs.append(spec)
        if generated["actors"] and generated["kind"] in {
                BOOTSTRAP_EVENT["STAY_STARTED"], BOOTSTRAP_EVENT["PRIOR_ROUTINE"],
                BOOTSTRAP_EVENT["CHOICE"], BOOTSTRAP_EVENT["ACTIVITY_COMPLETED"],
                BOOTSTRAP_EVENT["INTENTION_COMPLETED"], BOOTSTRAP_EVENT["INTENTION_UNSUPPORTED"],
                BOOTSTRAP_EVENT["OUTING_STARTED"], BOOTSTRAP_EVENT["OUTING_RETURNED"],
                BOOTSTRAP_EVENT["HOTEL_ARRIVAL"], BOOTSTRAP_EVENT["CHECKIN_COMPLETED"],
                BOOTSTRAP_EVENT["STAFF_SHIFT_SCHEDULED"], BOOTSTRAP_EVENT["STAFF_SHIFT_IN_PROGRESS"],
                BOOTSTRAP_EVENT["STAFF_SHIFT_STARTED"], BOOTSTRAP_EVENT["STAFF_SHIFT_ENDED"],
                BOOTSTRAP_EVENT["STAFF_COMMUTE_STARTED"],
                BOOTSTRAP_EVENT["STAFF_HOTEL_ARRIVAL"], BOOTSTRAP_EVENT["STAFF_OFFSITE_ARRIVAL"],
                BOOTSTRAP_EVENT["WEATHER_EXPOSURE"],
                BOOTSTRAP_EVENT["WOKE"]}:
            actor = generated["actors"][0]
            if actor in people_by_code:
                generated_payload = generated["payload"]
                if bootstrap_event_key_maps is not None:
                    lane = ("guest" if people_by_code[actor].role == Person.Role.GUEST else "staff")
                    lane_key_map = bootstrap_event_key_maps[lane]
                    if generated["key"] not in lane_key_map.values():
                        raise ValueError("Bootstrap event evidence has an unmapped event key")
                    generated_payload = _remap_bootstrap_event_references(
                        generated_payload, lane_key_map)
                evidence_specs.append({"event_key": generated["key"], "owner": people_by_code[actor],
                                      "subject_kind": "event", "subject_code": generated["key"],
                                      "predicate": generated["kind"], "value": generated_payload,
                                      "kind": EvidenceKind.EXPERIENCED.value,
                                      "source": "seeded_bootstrap_simulation",
                                      "learned_at": generated["time"],
                                      "effective_at": generated["time"]})

    guest_parties = defaultdict(list)
    for person in people_by_code.values():
        if person.role == Person.Role.GUEST and person.party_code:
            guest_parties[person.party_code].append(person)
    meal_schedule = {name.value: {"opens_at_seconds": window.start_seconds,
                                  "closes_at_seconds": window.end_seconds}
                     for name, window in resolved_schedule.meal_windows.items()}
    for party_code, members in sorted(guest_parties.items()):
        members.sort(key=lambda person: person.code)
        member_codes = [person.code for person in members]
        event_key = f"guest-checkin-information:{party_code}"
        event_specs.append({"key": event_key, "time": START_TIME, "priority": 7,
                            "kind": PartyMealEventName.CHECKIN_INFORMATION_PROVIDED.value,
                            "actors": member_codes,
                            "location": None,
                            "payload": {"party_code": party_code, "party_member_codes": member_codes,
                                        "meal_service_schedule": meal_schedule,
                                        "source": "hotel_checkin_information"}})
        for person in members:
            evidence_specs.extend((
                {"event_key": event_key, "owner": person,
                 "subject_kind": "world", "subject_code": party_code,
                 "predicate": EvidencePredicate.PARTY_ROSTER.value,
                 "value": {"member_codes": member_codes},
                 "kind": EvidenceKind.REPORTED.value, "source": "hotel_checkin_information",
                 "learned_at": START_TIME, "effective_at": START_TIME},
                {"event_key": event_key, "owner": person,
                 "subject_kind": "world", "subject_code": "hotel",
                 "predicate": EvidencePredicate.MEAL_SERVICE_SCHEDULE.value,
                 "value": meal_schedule,
                 "kind": EvidenceKind.REPORTED.value, "source": "hotel_checkin_information",
                 "learned_at": START_TIME, "effective_at": START_TIME},
            ))

    manager = (next(person for person in people_by_code.values()
                    if person.job_code == StaffJobName.HOTEL_MANAGER.value)
               if ratio_scenario else people_by_code["staff-manager"])
    staff = [person for person in people_by_code.values() if person.role == Person.Role.STAFF and person != manager]
    accommodation_policy_key = "staff-accommodation-policy"
    event_specs.append({
        "key": accommodation_policy_key, "time": START_TIME, "priority": 7,
        "kind": ScenarioEventName.STAFF_ACCOMMODATION_POLICY_PROVIDED.value,
        "actors": sorted(person.code for person in people_by_code.values()
                          if person.role == Person.Role.STAFF),
        "location": None,
        "payload": {"service": "staff_accommodation", "location_code": "reception",
                    "source": "hotel_staff_accommodation_policy"},
    })
    for person in people_by_code.values():
        if person.role == Person.Role.STAFF:
            evidence_specs.append({
                "event_key": accommodation_policy_key, "owner": person,
                "subject_kind": "world", "subject_code": "hotel",
                "predicate": EvidencePredicate.STAFF_ACCOMMODATION_POLICY.value,
                "value": {"service": "staff_accommodation", "location_code": "reception"},
                "kind": EvidenceKind.REPORTED.value,
                "source": "hotel_staff_accommodation_policy",
                "learned_at": START_TIME, "effective_at": START_TIME,
            })
    task_specs = []
    for template_code, definition in STAFF_WORK_DEFINITIONS.items():
        if definition.creation_mode == StaffWorkCreationModeName.DEMAND_DRIVEN:
            continue
        eligible_people = [person for person in people_by_code.values()
                           if person.job_code in {job.value for job in definition.eligible_jobs}]
        eligible_people.sort(key=lambda person: person.code)
        if not eligible_people and not ratio_scenario:
            raise ValueError(f"Staff work {template_code.value!r} has no eligible staff in this scenario")
        if definition.target_scope == StaffWorkTargetScopeName.FIXED_LOCATION:
            target_codes = [definition.location_code]
        elif definition.target_scope == StaffWorkTargetScopeName.GUEST_ROOMS:
            target_codes = sorted(location.code for location in locations.values() if location.party_code)
        else:
            raise ValueError(f"Unsupported staff work target scope {definition.target_scope!r}")
        if not target_codes:
            raise ValueError(f"Staff work {template_code.value!r} resolved no target locations")
        for target_code in target_codes:
            for occurrence in range(definition.occurrence_count):
                task_code = (f"{template_code.value}:{occurrence + 1:03}"
                             if definition.target_scope == StaffWorkTargetScopeName.FIXED_LOCATION else
                             f"{template_code.value}:{target_code}:{occurrence + 1:03}")
                available_at = definition.first_available_at + occurrence * definition.recurrence_interval_seconds
                expires_at = available_at + definition.recurrence_interval_seconds
                event_key = f"task-available:{task_code}" if available_at == START_TIME else None
                status = (StaffWorkStatusName.AVAILABLE.value if available_at <= START_TIME
                          else StaffWorkStatusName.SCHEDULED.value)
                task_specs.append({"code": task_code, "template_code": template_code.value,
                                   "status": status, "target": target_code,
                                   "available_at": available_at, "expires_at": expires_at,
                                   "event_key": event_key})
                if event_key:
                    active_workers = [person for person in eligible_people
                                      if staff_duty_context(person.staff_schedule_code, available_at)[1]
                                      != StaffDutyStateName.OFF_SHIFT]
                    active_worker_codes = {person.code for person in active_workers}
                    active_supervisor_codes = {
                        person.supervisor.code for person in active_workers if person.supervisor_id
                        and staff_duty_context(person.supervisor.staff_schedule_code, available_at)[1]
                        != StaffDutyStateName.OFF_SHIFT
                    }
                    event_specs.append({"key": event_key, "time": available_at, "priority": 8,
                                        "kind": StaffWorkEventName.AVAILABLE.value,
                                        "actors": sorted(active_worker_codes | active_supervisor_codes),
                                        "location": target_code,
                                        "payload": {"task_id": task_code, "task_code": template_code.value,
                                                    "available_at": available_at}})
    road_report_key = "road-closure-report"
    event_specs.append({"key": road_report_key, "time": STORM_TIME, "priority": 1,
                        "kind": "road_closure_report_received", "actors": [manager.code],
                        "location": "manager-office",
                        "payload": {"road_status": "closed", "source": "weather_service"}})
    evidence_specs.append({"event_key": road_report_key, "owner": manager, "subject_kind": "world",
                           "subject_code": "road", "predicate": "status", "value": "closed",
                           "kind": EvidenceKind.REPORTED.value, "source": "weather_service_update",
                           "learned_at": STORM_TIME, "effective_at": STORM_TIME})
    staff_arrival_times = {
        event["actors"][0]: event["time"] for event in bootstrap["events"]
        if event["kind"] == BOOTSTRAP_EVENT["STAFF_HOTEL_ARRIVAL"]
    }
    briefing_key = "manager-staff-road-briefing"
    briefing_time = max(STORM_TIME + 300, max(staff_arrival_times.values()))
    event_specs.append({"key": briefing_key, "time": briefing_time, "priority": 3,
                        "kind": "manager_shared_road_closure_internally",
                        "actors": [manager.code, *(person.code for person in staff)],
                        "location": None, "causal_key": road_report_key,
                        "payload": {"road_status": "closed", "recipients": [person.code for person in staff]}})
    for person in staff:
        evidence_specs.append({"event_key": briefing_key, "owner": person, "subject_kind": "world",
                               "subject_code": "road", "predicate": "status", "value": "closed",
                               "kind": EvidenceKind.REPORTED.value, "source": "manager_internal_briefing",
                               "learned_at": briefing_time, "effective_at": STORM_TIME})
    event_specs.append({"key": "simulation-start", "time": START_TIME, "priority": 9,
                        "kind": "simulation_started", "actors": [], "location": None,
                        "payload": {"clock": "18:00:00", "storm_shelter": True,
                    "bootstrap_ruleset": run.bootstrap_ruleset}})
    for person in people_by_code.values():
        event_specs.append({
            "key": f"person-state-init:{person.code}", "time": START_TIME, "priority": 8,
            "kind": PersonHistoryEventName.INITIALIZED.value, "actors": [person.code],
            "location": person.location.code, "person": person,
            "payload": {"activity_state": "none"},
        })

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
