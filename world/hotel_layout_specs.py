"""Pure, ordered layout specifications for the storm-hotel constructor."""

from collections.abc import Sequence


def _location_spec(
    *,
    code,
    name,
    floor,
    x,
    y,
    width,
    height,
    occupant_capacity,
    activities,
    capacities,
    access_roles,
    setting,
    known_to_roles=None,
    normalize_activities=True,
    party_code="",
    sleeping_capacity=None,
    designated_staff_bedroom=None,
):
    fields = {
        "code": code,
        "name": name,
        "floor": floor,
        "x": x + width / 2,
        "y": y + height / 2,
        "map_geometry": {"x": x, "y": y, "width": width, "height": height},
        "occupant_capacity": occupant_capacity,
        "activities": sorted(set(activities)) if normalize_activities else activities,
        "capacities": capacities,
        "access_roles": access_roles,
        "known_to_roles": (known_to_roles if known_to_roles is not None else
                           ["staff"] if setting == "staff_only" else ["guest", "staff"]),
        "party_code": party_code,
        "setting": setting,
    }
    if sleeping_capacity is not None:
        fields["sleeping_capacity"] = sleeping_capacity
    if designated_staff_bedroom is not None:
        fields["designated_staff_bedroom"] = designated_staff_bedroom
    return {"code": code, "fields": fields}


def build_hotel_layout_specs(
    *,
    guest_floor_count: int,
    restaurant_seat_capacity: int,
    injected_breakfast_report: bool,
    room_specs: Sequence[tuple[int, int, str, bool]],
    room_route_durations: Sequence[int],
    staff_room_specs: Sequence[tuple[str, int, str]],
    rooms_per_guest_floor: int,
    bedroom_occupant_capacity: int,
    bedroom_sleeping_capacity: int,
    sleep_activity: str,
    drink_water_activity: str,
    rest_activity: str,
):
    """Compose ordered Location payloads and logical edges from resolved inputs.

    This function deliberately owns no scenario selection, inventory policy,
    random draws, geometry validation, persistence, or connection-door logic.
    """
    if len(room_specs) != len(room_route_durations):
        raise ValueError("one room-route duration is required for each room specification")

    location_specs = [
        _location_spec(code="lobby", name="Lobby", floor=0, x=800, y=400, width=300,
                       height=200, occupant_capacity=100, activities=["read"], capacities={},
                       access_roles=["guest", "staff"], setting="quiet_public"),
        _location_spec(
            code="reception", name="Reception", floor=0, x=850, y=250, width=200,
            height=150, occupant_capacity=20,
            activities=["read"] if injected_breakfast_report else [],
            capacities={"read": 4} if injected_breakfast_report else {},
            access_roles=["guest", "staff"], setting="quiet_public",
        ),
        _location_spec(code="manager-office", name="Manager's office", floor=0, x=1050,
                       y=250, width=220, height=150, occupant_capacity=8, activities=[],
                       capacities={}, access_roles=["staff"], setting="staff_only"),
        _location_spec(
            code="staff-room", name="Staff room", floor=0, x=600, y=250, width=250,
            height=150, occupant_capacity=12,
            activities=["eat", "read", "watch_tv", rest_activity, drink_water_activity],
            capacities={"eat": 4, "read": 4, "watch_tv": 4, rest_activity: 4,
                        drink_water_activity: 12},
            access_roles=["staff"], setting="staff_only",
        ),
        _location_spec(code="kitchen", name="Kitchen", floor=0, x=600, y=0, width=250,
                       height=250, occupant_capacity=24, activities=[drink_water_activity],
                       capacities={drink_water_activity: 24}, access_roles=["staff"],
                       setting="staff_only"),
        _location_spec(code="security-post", name="Security post", floor=0, x=500, y=540,
                       width=300, height=150, occupant_capacity=12,
                       activities=[drink_water_activity],
                       capacities={drink_water_activity: 12}, access_roles=["staff"],
                       setting="staff_only"),
        _location_spec(code="corridor-f0", name="Ground floor corridor", floor=0, x=220,
                       y=400, width=580, height=140, occupant_capacity=100, activities=[],
                       capacities={}, access_roles=["guest", "staff"], setting="quiet_public"),
        _location_spec(code="restaurant", name="Restaurant", floor=0, x=350, y=0,
                       width=250, height=400, occupant_capacity=100,
                       activities=["eat", drink_water_activity],
                       capacities={"eat": restaurant_seat_capacity,
                                   drink_water_activity: 100},
                       access_roles=["guest", "staff"], setting="dining"),
        _location_spec(code="lounge", name="Lounge", floor=0, x=100, y=0, width=250,
                       height=400, occupant_capacity=100,
                       activities=["drink_water", "watch_tv", "play_games", "read"],
                       capacities={"drink_water": 100, "watch_tv": 4,
                                   "play_games": 4, "read": 4},
                       access_roles=["guest", "staff"], setting="communal"),
        _location_spec(code="stairs-f0", name="Ground floor stairs", floor=0, x=0, y=400,
                       width=220, height=244, occupant_capacity=100, activities=[], capacities={},
                       access_roles=["guest", "staff"], setting="quiet_public"),
    ]
    for floor in range(1, guest_floor_count + 1):
        location_specs.extend([
            _location_spec(code=f"stairs-f{floor}", name=f"Floor {floor} stairs", floor=floor,
                           x=0, y=400, width=220, height=244, occupant_capacity=100,
                           activities=[], capacities={}, access_roles=["guest", "staff"],
                           setting="quiet_public"),
            _location_spec(code=f"corridor-f{floor}", name=f"Floor {floor} corridor",
                           floor=floor, x=220, y=400, width=100, height=140,
                           occupant_capacity=100, activities=[], capacities={},
                           access_roles=["guest", "staff"], setting="quiet_public"),
        ])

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

    room_locations = []
    room_geometries_by_floor = {floor: [] for floor in range(1, guest_floor_count + 1)}
    for (floor, position, party_code, is_staff_bedroom), route_duration in zip(
        room_specs, room_route_durations, strict=True
    ):
        room_index = (floor - 1) * rooms_per_guest_floor + position
        party_code = party_code or ""
        room_code = (f"staff-bedroom-{room_index:03}" if is_staff_bedroom
                     else f"room-{room_index:03}")
        column = (position - 1) // 2
        is_upper = (position - 1) % 2 == 0
        room_x = 220 + column * 105
        room_y = 245 if is_upper else 540
        room_geometry = {"x": room_x, "y": room_y, "width": 105, "height": 155}
        occupant_capacity = 2 if is_staff_bedroom else bedroom_occupant_capacity
        sleeping_capacity = 2 if is_staff_bedroom else bedroom_sleeping_capacity
        activities = (["rest", sleep_activity] if is_staff_bedroom else
                      ["rest", sleep_activity, "watch_tv", "read", drink_water_activity])
        capacities = ({"rest": sleeping_capacity, sleep_activity: sleeping_capacity}
                      if is_staff_bedroom else
                      {"rest": sleeping_capacity, sleep_activity: sleeping_capacity,
                       "watch_tv": sleeping_capacity, "read": sleeping_capacity,
                       drink_water_activity: occupant_capacity})
        fields = _location_spec(
            code=room_code,
            name=(f"Staff bedroom {room_index}" if is_staff_bedroom
                  else f"Room {room_index}"),
            floor=floor,
            x=room_x,
            y=room_y,
            width=105,
            height=155,
            occupant_capacity=occupant_capacity,
            activities=activities,
            capacities=capacities,
            access_roles=["staff"] if is_staff_bedroom else ["guest", "staff"],
            setting="private",
            known_to_roles=["staff"],
            normalize_activities=False,
            party_code=party_code,
            sleeping_capacity=sleeping_capacity,
            designated_staff_bedroom=is_staff_bedroom,
        )
        room_locations.append(fields)
        room_geometries_by_floor[floor].append(room_geometry)
        edges.append((room_code, f"corridor-f{floor}", route_duration))

    corridor_geometry_updates = []
    corridor_geometry_by_floor = {
        spec["fields"]["floor"]: spec["fields"]["map_geometry"]
        for spec in location_specs if spec["code"].startswith("corridor-f")
    }
    for floor, room_geometries in room_geometries_by_floor.items():
        geometry = corridor_geometry_by_floor[floor].copy()
        if room_geometries:
            geometry["width"] = (
                max(item["x"] + item["width"] for item in room_geometries)
                - geometry["x"]
            )
        corridor_geometry_updates.append((floor, geometry))

    staff_floor_locations = []
    if staff_room_specs:
        floor = guest_floor_count + 1
        stairs = f"stairs-f{floor}"
        corridor = f"corridor-f{floor}"
        room_width = 105
        corridor_width = ((len(staff_room_specs) + 1) // 2) * room_width
        staff_floor_locations.extend([
            _location_spec(code=stairs, name="Staff floor stairs", floor=floor, x=0,
                           y=400, width=220, height=244, occupant_capacity=12, activities=[],
                           capacities={}, access_roles=["staff"], setting="staff_only"),
            _location_spec(code=corridor, name="Staff bedroom corridor", floor=floor,
                           x=220, y=400, width=corridor_width, height=140,
                           occupant_capacity=12, activities=[], capacities={},
                           access_roles=["staff"], setting="staff_only"),
        ])
        edges.extend([(f"stairs-f{guest_floor_count}", stairs, 75), (stairs, corridor, 35)])
        for _, position, code in staff_room_specs:
            x = 220 + ((position - 1) // 2) * room_width
            y = 245 if position % 2 else 540
            staff_floor_locations.append(_location_spec(
                code=code,
                name=f"Staff bedroom {position}",
                floor=floor,
                x=x,
                y=y,
                width=room_width,
                height=155,
                occupant_capacity=2,
                activities=["rest", sleep_activity],
                capacities={"rest": 2, sleep_activity: 2},
                access_roles=["staff"],
                setting="private",
                known_to_roles=["staff"],
                sleeping_capacity=2,
                designated_staff_bedroom=True,
            ))
            edges.append((code, corridor, 30))

    return {
        "base_locations": location_specs,
        "room_locations": room_locations,
        "corridor_geometry_updates": corridor_geometry_updates,
        "staff_floor_locations": staff_floor_locations,
        "connections": edges,
    }
