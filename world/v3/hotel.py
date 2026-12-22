"""Declared first-hotel inputs for v3 Run construction."""

from dataclasses import dataclass


@dataclass(frozen=True)
class HotelSettings:
    """Persistable effective settings for the first declared hotel."""

    meal_preparation_seconds: int = 900
    room_cleaning_seconds: int = 1200
    restaurant_tables: int = 8
    seed: int = 1

    def __post_init__(self) -> None:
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
        if self.start_time < 0:
            raise ValueError("hotel start time must be non-negative")
        if self.guest_count < 1:
            raise ValueError("the first hotel requires at least one guest")
        if self.cook_count < 2:
            raise ValueError("the 24-hour first-hotel rota requires at least two cooks")
        if self.housekeeper_count < 1:
            raise ValueError("the first hotel requires a housekeeper")
