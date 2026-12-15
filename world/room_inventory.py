"""Deterministic generation of guest bedroom inventory and party assignments."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass
from typing import Literal


STAFF_ROOM_COUNT_VALUES = (0, 6)
ROOMS_PER_FLOOR = 20


@dataclass(frozen=True)
class RoomSlot:
    """One deterministic bedroom position in an exact party/staff inventory."""

    floor: int
    position: int
    room_kind: Literal["guest-bedroom", "staff-bedroom"]
    party_code: str | None


def make_exact_room_slots(
    *, party_codes: list[str], staff_room_count: int
) -> list[RoomSlot]:
    """Allocate exactly one slot per guest party and configured staff bedroom.

    Guest parties occupy the first slots in input order. Staff bedrooms follow
    them in the same stable 20-position hotel-wide sequence. This path does not
    create vacancy records and is separate from the legacy seeded inventory.
    """
    if (not isinstance(party_codes, list) or not party_codes
            or any(not isinstance(code, str) or not code.strip() for code in party_codes)):
        raise ValueError("party_codes must contain at least one nonempty string")
    if len(set(party_codes)) != len(party_codes):
        raise ValueError("party_codes must be unique")
    if type(staff_room_count) is not int or staff_room_count < 0:
        raise ValueError("staff_room_count must be a nonnegative integer")

    slots = [
        RoomSlot(
            floor=(slot_number - 1) // ROOMS_PER_FLOOR + 1,
            position=(slot_number - 1) % ROOMS_PER_FLOOR + 1,
            room_kind="guest-bedroom",
            party_code=party_code,
        )
        for slot_number, party_code in enumerate(party_codes, start=1)
    ]
    slots.extend(
        RoomSlot(
            floor=(slot_number - 1) // ROOMS_PER_FLOOR + 1,
            position=(slot_number - 1) % ROOMS_PER_FLOOR + 1,
            room_kind="staff-bedroom",
            party_code=None,
        )
        for slot_number in range(len(party_codes) + 1,
                                 len(party_codes) + staff_room_count + 1)
    )
    return slots


def make_staff_room_inventory(*, guest_floor_count: int, staff_room_count: int) -> list[tuple[int, int, str]]:
    """Return the opt-in staff-bedroom slots on a separate appended floor."""
    if type(guest_floor_count) is not int or guest_floor_count <= 0:
        raise ValueError("guest_floor_count must be a positive integer")
    if type(staff_room_count) is not int or staff_room_count not in STAFF_ROOM_COUNT_VALUES:
        raise ValueError("staff_room_count must be 0 or 6")
    if staff_room_count == 0:
        return []
    return [
        (guest_floor_count + 1, position, f"staff-bedroom-{position:02}")
        for position in range(1, staff_room_count + 1)
    ]


def make_room_inventory(
    *, party_codes: list[str], rooms_per_floor: int, seed: int
) -> list[tuple[int, int, str | None]]:
    """Return every room slot and its party assignment, or ``None`` when vacant.

    Guest floors always have the same number of rooms. A spare floor is added
    when party count is an exact multiple so that generated hotels retain some
    initially vacant stock. Vacancies are distributed as evenly as possible.
    """
    if (not isinstance(party_codes, list) or not party_codes
            or any(not isinstance(code, str) or not code.strip() for code in party_codes)):
        raise ValueError("party_codes must contain at least one nonempty string")
    if len(set(party_codes)) != len(party_codes):
        raise ValueError("party_codes must be unique")
    if type(rooms_per_floor) is not int or rooms_per_floor <= 0:
        raise ValueError("rooms_per_floor must be a positive integer")
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("seed must be an integer from 0 through 2147483647")

    party_count = len(party_codes)
    floor_count = party_count // rooms_per_floor + 1
    total_rooms = floor_count * rooms_per_floor
    vacancy_count = total_rooms - party_count
    vacancies_per_floor, extra_vacancy_floors = divmod(vacancy_count, floor_count)

    # Use a namespaced digest instead of Python's randomized hash() or the
    # scenario's shared RNG so unrelated population draws cannot move rooms.
    stream_seed = int.from_bytes(
        hashlib.sha256(f"survival-simulator:room-inventory:v1:{seed}".encode("ascii")).digest(),
        byteorder="big",
    )
    rng = random.Random(stream_seed)

    floor_order = list(range(1, floor_count + 1))
    rng.shuffle(floor_order)
    vacancies_by_floor = {
        floor: vacancies_per_floor for floor in range(1, floor_count + 1)
    }
    for floor in floor_order[:extra_vacancy_floors]:
        vacancies_by_floor[floor] += 1

    assigned_parties = list(party_codes)
    rng.shuffle(assigned_parties)
    next_party = iter(assigned_parties)
    inventory = []
    for floor in range(1, floor_count + 1):
        positions = list(range(1, rooms_per_floor + 1))
        rng.shuffle(positions)
        vacant_positions = set(positions[:vacancies_by_floor[floor]])
        inventory.extend(
            (floor, position, None if position in vacant_positions else next(next_party))
            for position in range(1, rooms_per_floor + 1)
        )
    return inventory
