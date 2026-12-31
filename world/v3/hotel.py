"""Declared first-hotel inputs for v3 Run construction."""

from dataclasses import dataclass

from world.codex import STAFF_SCHEDULE_DEFINITIONS, StaffScheduleName
from world.scenario_contract import MEAL_SLOT_CAPACITY_VALUES
from world.scenarios.catalog import resolve_scenario
from world.scenarios.contracts import ScenarioName


FIRST_HOTEL_START_TIME = 18 * 3600
FIRST_HOTEL_COOK_COUNT = 4
FIRST_HOTEL_HOUSEKEEPER_COUNT = 2
FIRST_HOTEL_GUEST_COUNT_OPTIONS = (1, 4, 12)
FIRST_HOTEL_DEFAULT_GUEST_COUNT = 12
MEAL_DURATION_MIN_SECONDS = 1
MEAL_DURATION_MAX_SECONDS = 32_767
ROOM_CLEANING_SECONDS_OPTIONS = (300, 600, 900)


@dataclass(frozen=True)
class HotelSettings:
    """Persistable effective settings for the first declared hotel."""

    meal_preparation_seconds: int = 300
    meal_eating_seconds: int = 600
    meal_slot_capacity: int = 3
    room_cleaning_seconds: int = 600
    restaurant_tables: int = 8
    seed: int = 1

    def __post_init__(self) -> None:
        for name in ("meal_preparation_seconds", "meal_eating_seconds", "meal_slot_capacity",
                     "room_cleaning_seconds", "restaurant_tables", "seed"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} must be an integer")
        for name in ("meal_preparation_seconds", "meal_eating_seconds"):
            value = getattr(self, name)
            if not MEAL_DURATION_MIN_SECONDS <= value <= MEAL_DURATION_MAX_SECONDS:
                raise ValueError(f"{name} must be between 1 and 32767 seconds")
        if self.meal_slot_capacity not in MEAL_SLOT_CAPACITY_VALUES:
            raise ValueError(
                f"meal_slot_capacity must be one of {list(MEAL_SLOT_CAPACITY_VALUES)}",
            )
        if self.room_cleaning_seconds <= 0:
            raise ValueError("room cleaning duration must be positive")
        if self.restaurant_tables <= 0:
            raise ValueError("the restaurant must have at least one table")
        if not 0 <= self.seed < 2**31:
            raise ValueError("seed must be between 0 and 2147483647")


@dataclass(frozen=True)
class HotelStart:
    """Small declared initial situation; richer scenario policy comes later."""

    code: str = ScenarioName.FIRST_HOTEL.value
    start_time: int = FIRST_HOTEL_START_TIME
    guest_count: int = FIRST_HOTEL_DEFAULT_GUEST_COUNT
    cook_count: int = FIRST_HOTEL_COOK_COUNT
    housekeeper_count: int = FIRST_HOTEL_HOUSEKEEPER_COUNT

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("hotel start code cannot be empty")
        for name in ("start_time", "guest_count", "cook_count", "housekeeper_count"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} must be an integer")
        if self.start_time < 0:
            raise ValueError("hotel start time must be non-negative")
        if self.guest_count < 1:
            raise ValueError("the first hotel requires at least one guest")
        if self.cook_count < 4:
            raise ValueError("the 24-hour first-hotel rota requires two qualified cooks per shift")
        if self.housekeeper_count < 1:
            raise ValueError("the first hotel requires a housekeeper")


def default_restaurant_tables_for_guest_count(guest_count: int) -> int:
    """Keep the current UI's small, guest-scaled table count in the API default."""
    if type(guest_count) is not int or guest_count < 1:
        raise ValueError("guest_count must be a positive integer")
    return min(HotelSettings().restaurant_tables, max(1, (guest_count + 1) // 2))


COOK_ROTA = (
    StaffScheduleName.DAY_COOK_EARLY,
    StaffScheduleName.DAY_COOK_LATE,
    StaffScheduleName.OVERNIGHT_COOK_EARLY,
    StaffScheduleName.OVERNIGHT_COOK_LATE,
)
SECONDS_PER_DAY = 86_400


def cook_coverage_at(schedule_codes, second_of_day: int) -> int:
    """Count qualified cooks on shift and outside their scheduled break."""
    second = second_of_day % SECONDS_PER_DAY
    count = 0
    for schedule_code in schedule_codes:
        definition = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
        if definition.job_code.value not in {"cook", "head_chef"}:
            continue
        if definition.shift.value == "day":
            on_shift = 6 * 3600 <= second < 18 * 3600
        else:
            on_shift = second >= 18 * 3600 or second < 6 * 3600
        on_break = definition.break_start_seconds <= second < definition.break_end_seconds
        count += int(on_shift and not on_break)
    return count


def cook_is_available(schedule_code, at: int) -> bool:
    definition = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(schedule_code)]
    if definition.job_code.value not in {"cook", "head_chef"}:
        return False
    second = at % SECONDS_PER_DAY
    if definition.shift.value == "day":
        on_shift = 6 * 3600 <= second < 18 * 3600
    else:
        on_shift = second >= 18 * 3600 or second < 6 * 3600
    on_break = definition.break_start_seconds <= second < definition.break_end_seconds
    return on_shift and not on_break


def validate_cook_coverage(schedule_codes) -> None:
    boundaries = {0, SECONDS_PER_DAY, 6 * 3600, 18 * 3600}
    for code in schedule_codes:
        definition = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(code)]
        boundaries.update((definition.break_start_seconds, definition.break_end_seconds))
    ordered = sorted(boundaries)
    for start, end in zip(ordered, ordered[1:]):
        if cook_coverage_at(schedule_codes, (start + end) // 2) < 1:
            raise ValueError(f"cook rota has no qualified coverage during {start}-{end}")


def setup_configuration_payload() -> dict:
    """Return the declared first-hotel setup contract, without v2 scenario policy."""
    defaults = HotelSettings()
    preset = resolve_scenario(ScenarioName.FIRST_HOTEL.value)
    if preset is None:
        raise RuntimeError("the first-hotel scenario preset is not registered")
    from world.v3.meal_schedule import resolve_v3_meal_windows
    return {
        "schema_version": 3,
        "scenario": {
            "code": preset.code.value,
            "label": preset.label,
            "version": preset.version,
        },
        "start": {
            "start_time": FIRST_HOTEL_START_TIME,
            "guest_count": FIRST_HOTEL_DEFAULT_GUEST_COUNT,
            "cook_count": FIRST_HOTEL_COOK_COUNT,
            "housekeeper_count": FIRST_HOTEL_HOUSEKEEPER_COUNT,
            "receptionist_count": 3,
        },
        "arrival_policy": {
            "seconds_after_start_by_guest_code": {
                "guest-001": 1800,
                "guest-002": 2700,
            },
            "arrivals_by_guest_count": {"1": 0, "4": 2, "12": 2},
        },
        "guest_count_options": list(FIRST_HOTEL_GUEST_COUNT_OPTIONS),
        "settings": {
            "meal_preparation_seconds": {
                "default": defaults.meal_preparation_seconds,
                "min": MEAL_DURATION_MIN_SECONDS,
                "max": MEAL_DURATION_MAX_SECONDS,
            },
            "meal_eating_seconds": {
                "default": defaults.meal_eating_seconds,
                "min": MEAL_DURATION_MIN_SECONDS,
                "max": MEAL_DURATION_MAX_SECONDS,
            },
            "meal_slot_capacity": {
                "default": defaults.meal_slot_capacity,
                "options": list(MEAL_SLOT_CAPACITY_VALUES),
            },
            "room_cleaning_seconds": {
                "default": defaults.room_cleaning_seconds,
                "options": list(ROOM_CLEANING_SECONDS_OPTIONS),
            },
            "restaurant_tables": {
                "default": defaults.restaurant_tables,
                "default_by_guest_count": {
                    str(count): default_restaurant_tables_for_guest_count(count)
                    for count in FIRST_HOTEL_GUEST_COUNT_OPTIONS
                },
            },
            "meal_service_windows": resolve_v3_meal_windows(),
        },
    }
