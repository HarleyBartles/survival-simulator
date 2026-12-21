"""Persist the Run's seeded hotel layout in its established creation order."""

from hashlib import sha256

from world.codex import ActivityName
from world.hotel_layout_specs import build_hotel_layout_specs
from world.map_layout import doorway_between, grid_capacity
from world.models import Connection, Location, RestaurantTable, Run, StaffRoomSleepingPlace
from world.room_inventory import (ROOMS_PER_FLOOR as ROOM_SLOTS_PER_FLOOR,
                                  make_exact_room_slots,
                                  make_staff_room_inventory)
from world.scenarios.contracts import (BOOTSTRAP_RULESET_ID,
                                     CAPACITY_STUDY_BOOTSTRAP_RULESET_ID, LIVE_START)
from world.scenarios.catalog import ScenarioName
from world.scenarios.manifest import scenario_manifest_for_preset

START_TIME = LIVE_START
ROOMS_PER_GUEST_FLOOR = ROOM_SLOTS_PER_FLOOR
BEDROOM_SLEEPING_CAPACITY = 3
BEDROOM_OCCUPANT_CAPACITY = 6
INJECTED_BREAKFAST_REPORT_SCENARIO = ScenarioName.INJECTED_BREAKFAST_REPORT.value


def persist_run_and_layout(inputs, *, scenario, scenario_rng, faker_factory,
                           room_inventory_factory):
    run = Run.objects.create(scenario=scenario,
                             scenario_manifest=scenario_manifest_for_preset(inputs.scenario_preset),
                             seed=inputs.seed, provider=inputs.provider,
                             guest_count=inputs.selected_guest_count,
                             meal_slot_capacity=inputs.meal_slot_capacity,
                             meal_preparation_seconds=inputs.meal_preparation_seconds,
                             guest_room_cleaning_seconds=inputs.guest_room_cleaning_seconds,
                             reception_service_capacity=inputs.reception_service_capacity,
                             schedule=inputs.resolved_schedule.model_dump(mode="json"),
                             observation_end_seconds=inputs.observation_end_seconds,
                             staff_room_count=inputs.staff_room_count,
                             staff_room_time_sharing_enabled=inputs.staff_room_time_sharing_enabled,
                             staff_room_offer_response_seconds=inputs.staff_room_offer_response_seconds,
                             simulation_time=START_TIME,
                             bootstrap_ruleset=(CAPACITY_STUDY_BOOTSTRAP_RULESET_ID
                                                if inputs.capacity_study_scenario
                                                else BOOTSTRAP_RULESET_ID))
    RestaurantTable.objects.bulk_create([
        RestaurantTable(run=run, code=table.code, seat_capacity=table.seat_capacity)
        for table in inputs.restaurant_tables
    ])
    restaurant_seat_capacity = sum(table.seat_capacity for table in inputs.restaurant_tables)
    party_rng = scenario_rng(inputs.seed, "party-sizes")
    route_rng = scenario_rng(inputs.seed, "route-durations")
    profile_rng = scenario_rng(inputs.seed, "person-profiles")
    fake = faker_factory("en_US")
    name_seed = int.from_bytes(sha256(
        f"survival-simulator:storm-hotel:names:v1:{inputs.seed}".encode("ascii")
    ).digest(), byteorder="big")
    fake.seed_instance(name_seed)

    guest_count = (inputs.roster_analysis.guest_count if inputs.ratio_scenario
                   else inputs.selected_guest_count if inputs.capacity_study_scenario
                   else inputs.person_count - len(inputs.roster))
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
    if inputs.ratio_scenario:
        exact_slots = make_exact_room_slots(
            party_codes=[party["code"] for party in parties], staff_room_count=inputs.staff_room_count,
        )
        room_specs = [(slot.floor, slot.position, slot.party_code,
                       slot.room_kind == "staff-bedroom") for slot in exact_slots]
    else:
        legacy_inventory = room_inventory_factory(
            party_codes=[party["code"] for party in parties],
            rooms_per_floor=ROOMS_PER_GUEST_FLOOR, seed=inputs.seed,
        )
        room_specs = [(floor, position, party_code, False)
                      for floor, position, party_code in legacy_inventory]
    guest_floor_count = max(floor for floor, _, _, _ in room_specs)
    if guest_floor_count > 32767:
        raise ValueError("generated floor count exceeds the stored Location.floor maximum 32767")
    party_by_code = {party["code"]: party for party in parties}

    staff_room_specs = ()
    if not inputs.ratio_scenario and inputs.staff_room_count:
        staff_room_specs = make_staff_room_inventory(
            guest_floor_count=guest_floor_count, staff_room_count=inputs.staff_room_count,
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
    if inputs.staff_room_time_sharing_enabled:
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
    return run, {
        "restaurant_seat_capacity": restaurant_seat_capacity,
        "parties": parties,
        "locations": locations,
        "layout_specs": layout_specs,
        "profile_rng": profile_rng,
        "fake": fake,
    }
