"""Resolve and validate all scenario inputs before the first database write."""

from dataclasses import dataclass
import secrets

from world.capacity_study import CAPACITY_STUDY_SCENARIO, validate_capacity_study_roster
from world.codex import DEFAULT_MEAL_PREPARATION_SECONDS, DEFAULT_MEAL_SLOT_CAPACITY
from world.codex import DEFAULT_STAFF_ROOM_OFFER_RESPONSE_SECONDS, StaffJobName
from world.meal_capacity import normalize_meal_preparation_seconds, normalize_meal_slot_capacity
from world.provider_catalog import DECISION_PROVIDER_CATALOG, DEFAULT_DECISION_PROVIDER, DecisionProviderCode
from world.room_inventory import STAFF_ROOM_COUNT_VALUES
from world.restaurant_tables import DEFAULT_RESTAURANT_TABLE_CAPACITIES, restaurant_table_definitions
from world.run_schedule import resolve_run_schedule
from world.scenarios.catalog import resolve_scenario
from world.scenarios.contracts import (DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS, LIVE_START,
                                     RECEPTION_SERVICE_CAPACITY_VALUES,
                                     ScenarioName)
from world.scenarios.rosters import (MANAGEMENT_COVERAGE_SCENARIOS,
                                    StaffRosterMember, staff_roster_for_scenario,
                                    validate_staff_roster)
from world.people.roster_validation import StaffRosterEntry, analyze_staff_roster

MAX_SUPPORTED_PERSON_COUNT = 112
STORM_HOTEL_SCENARIO = ScenarioName.STORM_HOTEL.value
RATIO_STAFFED_HOTEL_SCENARIO = ScenarioName.RATIO_STAFFED_HOTEL.value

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


@dataclass(frozen=True)
class ResolvedScenarioInputs:
    scenario_preset: object
    ratio_scenario: bool
    capacity_study_scenario: bool
    selected_guest_count: int | None
    person_count: int
    roster: list
    roster_analysis: object
    staff_room_count: int
    seed: int
    provider: str
    meal_slot_capacity: int
    meal_preparation_seconds: int
    guest_room_cleaning_seconds: int
    reception_service_capacity: int
    restaurant_tables: list
    resolved_schedule: object
    observation_end_seconds: int | None
    staff_room_time_sharing_enabled: bool
    staff_room_offer_response_seconds: int


def ratio_roster_members(staff_roster, schedule):
    if not isinstance(staff_roster, list) or not staff_roster:
        raise ValueError("staff_roster must be a nonempty typed staff roster")
    if any(not isinstance(member, StaffRosterEntry) for member in staff_roster):
        raise ValueError("staff_roster entries must use the typed roster contract")
    analysis = analyze_staff_roster(staff_roster, schedule)
    if analysis.structural_errors:
        raise ValueError("staff_roster has structural errors: " + "; ".join(
            error.message for error in analysis.structural_errors
        ))
    return [StaffRosterMember(
        code=member.code, job_code=member.job_code, schedule_code=member.schedule_code,
        gender="", post_code=_RATIO_STAFF_POSTS[member.job_code],
        supervisor_code=member.supervisor_code,
    ) for member in staff_roster], analysis


def supervisor_first_roster(roster):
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


def validate_population(scenario, person_count):
    from world.scenarios.rosters import MANAGEMENT_COVERAGE_PERSON_COUNT, MINIMUM_PERSON_COUNT
    if type(person_count) is not int or not MINIMUM_PERSON_COUNT <= person_count <= MAX_SUPPORTED_PERSON_COUNT:
        raise ValueError(
            f"person_count must be between {MINIMUM_PERSON_COUNT} and {MAX_SUPPORTED_PERSON_COUNT}"
        )
    if scenario in MANAGEMENT_COVERAGE_SCENARIOS and person_count != MANAGEMENT_COVERAGE_PERSON_COUNT:
        raise ValueError("management coverage scenarios require exactly 112 people")


def resolve_inputs(*, person_count, guest_count, seed, provider,
                   meal_slot_capacity=DEFAULT_MEAL_SLOT_CAPACITY,
                   meal_preparation_seconds=DEFAULT_MEAL_PREPARATION_SECONDS,
                   guest_room_cleaning_seconds=DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                   reception_service_capacity=DEFAULT_RECEPTION_SERVICE_CAPACITY,
                   restaurant_table_capacities=DEFAULT_RESTAURANT_TABLE_CAPACITIES,
                   scenario=STORM_HOTEL_SCENARIO, schedule=None, observation_end_seconds=None,
                   staff_room_count=None,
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
        roster, roster_analysis = ratio_roster_members(staff_roster, schedule)
        person_count = roster_analysis.total_count
    elif capacity_study_scenario:
        if person_count is not None:
            raise ValueError("person_count cannot be supplied for capacity_study")
        resolved_schedule = resolve_run_schedule(schedule)
        typed_roster = validate_capacity_study_roster(
            staff_roster, guest_count=guest_count, schedule=resolved_schedule,
            population_limit=MAX_SUPPORTED_PERSON_COUNT,
        )
        roster = supervisor_first_roster([
            StaffRosterMember(
                code=member.code, job_code=member.job_code, schedule_code=member.schedule_code,
                gender="", post_code=_RATIO_STAFF_POSTS[member.job_code],
                supervisor_code=member.supervisor_code,
            ) for member in typed_roster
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
        validate_population(scenario, person_count)
        roster_analysis = None
    if ratio_scenario and staff_room_count is None:
        staff_room_count = (len(roster) + 2) // 3
    elif staff_room_count is None:
        staff_room_count = 0
    if type(staff_room_count) is not int or staff_room_count < 0:
        raise ValueError("staff_room_count must be a nonnegative integer")
    if ratio_scenario:
        from world.models import Run
        max_staff_rooms = max(
            (validator.limit_value for validator in Run._meta.get_field("staff_room_count").validators
             if hasattr(validator, "limit_value")), default=32767,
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
    return ResolvedScenarioInputs(
        scenario_preset, ratio_scenario, capacity_study_scenario, selected_guest_count,
        person_count, roster, roster_analysis, staff_room_count, seed, provider,
        meal_slot_capacity, meal_preparation_seconds, guest_room_cleaning_seconds,
        reception_service_capacity, restaurant_tables, resolved_schedule, observation_end_seconds,
        staff_room_time_sharing_enabled, staff_room_offer_response_seconds,
    )
