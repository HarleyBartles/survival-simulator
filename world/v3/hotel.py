"""Declared first-hotel inputs for v3 Run construction."""

from dataclasses import dataclass

from world.codex import STAFF_SCHEDULE_DEFINITIONS, StaffScheduleName


@dataclass(frozen=True)
class HotelSettings:
    """Persistable effective settings for the first declared hotel."""

    meal_preparation_seconds: int = 900
    room_cleaning_seconds: int = 1200
    restaurant_tables: int = 8
    seed: int = 1

    def __post_init__(self) -> None:
        for name in ("meal_preparation_seconds", "room_cleaning_seconds", "restaurant_tables", "seed"):
            if type(getattr(self, name)) is not int:
                raise ValueError(f"{name} must be an integer")
        if self.meal_preparation_seconds <= 0:
            raise ValueError("meal preparation duration must be positive")
        if self.room_cleaning_seconds <= 0:
            raise ValueError("room cleaning duration must be positive")
        if self.restaurant_tables <= 0:
            raise ValueError("the restaurant must have at least one table")
        if not 0 <= self.seed < 2**31:
            raise ValueError("seed must be between 0 and 2147483647")


@dataclass(frozen=True)
class HotelStart:
    """Small declared initial situation; richer scenario policy comes later."""

    code: str
    start_time: int
    guest_count: int
    cook_count: int
    housekeeper_count: int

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
