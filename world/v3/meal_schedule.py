"""Definition-5 v3 restaurant service-window contract."""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from world.scenario_contract import SECONDS_PER_DAY


class V3MealServiceWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    start_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    end_seconds: StrictInt = Field(gt=0, le=SECONDS_PER_DAY)

    @model_validator(mode="after")
    def validate_interval(self):
        if self.start_seconds >= self.end_seconds:
            raise ValueError("meal-service window must be a positive same-day interval")
        return self


class V3MealServiceWindows(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    breakfast: V3MealServiceWindow
    lunch: V3MealServiceWindow
    dinner: V3MealServiceWindow

    @model_validator(mode="after")
    def validate_order(self):
        ordered = (self.breakfast, self.lunch, self.dinner)
        if any(left.end_seconds > right.start_seconds
               for left, right in zip(ordered, ordered[1:])):
            raise ValueError("meal-service windows must be ordered and nonoverlapping")
        return self


DEFAULT_V3_MEAL_WINDOWS = {
    "breakfast": {"start_seconds": 7 * 3600, "end_seconds": 9 * 3600},
    "lunch": {"start_seconds": 12 * 3600, "end_seconds": 14 * 3600},
    "dinner": {"start_seconds": 18 * 3600, "end_seconds": 22 * 3600},
}


def resolve_v3_meal_windows(windows=None):
    """Return a strict JSON-ready definition-5 schedule snapshot."""
    try:
        return V3MealServiceWindows.model_validate(
            DEFAULT_V3_MEAL_WINDOWS if windows is None else windows,
        ).model_dump(mode="json")
    except (TypeError, ValueError) as error:
        raise ValueError(f"invalid v3 meal-service windows: {error}") from error
