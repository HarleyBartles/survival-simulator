"""Seeded scenario bootstrap and compatibility facade for scenario setup imports."""

# ruff: noqa: F401 - imported names remain public compatibility bindings.

import random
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
from world.scenarios.contracts import (BOOTSTRAP_RULESET_ID, CAPACITY_STUDY_BOOTSTRAP_RULESET_ID,
                                    LIVE_START,
                                    DEFAULT_GUEST_ROOM_CLEANING_SECONDS,
                                    GUEST_ROOM_CLEANING_DURATION_OPTIONS_SECONDS,
                                     DEFAULT_RECEPTION_SERVICE_CAPACITY,
                                     RECEPTION_SERVICE_CAPACITY_VALUES,
                                    STORM_START, STORM_START_EVENT_KEY as STORM_START_EVENT_KEY,
                                    ScenarioName)
from world.run_schedule import resolve_run_schedule
from world.scenarios.catalog import SCENARIO_NAMES, resolve_scenario
from world.scenarios.manifest import scenario_manifest_for_preset
from world.people.roster_validation import StaffRosterEntry, analyze_staff_roster
from world.scenarios.bootstrap_events import (
    _BOOTSTRAP_EVENT_REFERENCE_FIELDS as _BOOTSTRAP_EVENT_REFERENCE_FIELDS,
    _event,
    _merge_capacity_study_bootstrap_lanes,
    _ordered_event_specs,
    _remap_bootstrap_event_key_reference as _remap_bootstrap_event_key_reference,
    _remap_bootstrap_event_references as _remap_bootstrap_event_references,
)
from world.scenarios.bootstrap_inputs import build_scenario_bootstrap_inputs
from world.scenarios.initial_world_facts import build_initial_world_fact_specs
from world.scenarios.rosters import (MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                                    MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO,
                                    MANAGEMENT_COVERAGE_PERSON_COUNT,
                                    MANAGEMENT_COVERAGE_SCENARIOS, MINIMUM_PERSON_COUNT,
                                    STAFF_COUNT, STAFF_ROSTER, StaffRosterMember,
                                    staff_roster_for_scenario, validate_staff_roster)
from world.scenarios.setup.inputs import (_RATIO_STAFF_POSTS,
                                          ratio_roster_members as _ratio_roster_members,
                                          supervisor_first_roster as _supervisor_first_roster,
                                          validate_population as validate_scenario_population)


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
    from world.scenarios.setup.bootstrap import build_bootstrap
    from world.scenarios.setup.inputs import resolve_inputs
    from world.scenarios.setup.layout import persist_run_and_layout
    from world.scenarios.setup.persistence import persist_bootstrap

    inputs = resolve_inputs(
        person_count=person_count, guest_count=guest_count, seed=seed, provider=provider,
        meal_slot_capacity=meal_slot_capacity,
        meal_preparation_seconds=meal_preparation_seconds,
        guest_room_cleaning_seconds=guest_room_cleaning_seconds,
        reception_service_capacity=reception_service_capacity,
        restaurant_table_capacities=restaurant_table_capacities,
        scenario=scenario, schedule=schedule,
        observation_end_seconds=observation_end_seconds, staff_room_count=staff_room_count,
        staff_room_offer_response_seconds=staff_room_offer_response_seconds,
        staff_room_time_sharing_enabled=staff_room_time_sharing_enabled,
        staff_roster=staff_roster,
    )
    run, layout = persist_run_and_layout(
        inputs, scenario=scenario, scenario_rng=_scenario_rng, faker_factory=Faker,
        room_inventory_factory=make_room_inventory,
    )
    bootstrap = build_bootstrap(
        inputs, layout, scenario=scenario, bootstrap_simulator=simulate_bootstrap_day,
        supervisor_first_roster=_supervisor_first_roster,
    )
    return persist_bootstrap(
        run, inputs, layout, bootstrap, ordered_event_specs=_ordered_event_specs, event_builder=_event,
    )
