"""Definition-5+ v3 restaurant service-window contract."""

from world.codex import MealWindowName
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
MAX_MEAL_SERVICE_WAIT_SECONDS = 60 * 60
MEAL_OPPORTUNITY_ATTENTION_SPAN_SECONDS = 60 * 60
PRE_SERVICE_ATTENTION_PURPOSE = "guest-pre-service-meal-attention-v1"


def resolve_v3_meal_windows(windows=None):
    """Return a strict JSON-ready service-window schedule snapshot."""
    try:
        return V3MealServiceWindows.model_validate(
            DEFAULT_V3_MEAL_WINDOWS if windows is None else windows,
        ).model_dump(mode="json")
    except (TypeError, ValueError) as error:
        raise ValueError(f"invalid v3 meal-service windows: {error}") from error


def meal_windows_for_run(run):
    """Return persisted definition-5+ windows, leaving historical Runs unchanged."""
    if (run is None or (run.scenario_manifest or {}).get("definition_version") not in {"5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23"}):
        return None
    settings = (run.v3_configuration or {}).get("effective_settings", {})
    windows = settings.get("meal_service_windows")
    if windows is None:
        raise ValueError("definition-5 Run is missing its persisted meal-service windows")
    return resolve_v3_meal_windows(windows)


def is_meal_service_close_boundary(run, at: int) -> bool:
    """Whether an absolute simulation second is one of this Run's close instants."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return False
    second_of_day = at % SECONDS_PER_DAY
    return any(window["end_seconds"] == second_of_day for window in windows.values())


def is_meal_service_open_at(run, at: int) -> bool:
    """Whether a definition-5 service window includes this local second."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return False
    second_of_day = at % SECONDS_PER_DAY
    return any(window["start_seconds"] <= second_of_day < window["end_seconds"]
               for window in windows.values())


def next_meal_service_close_after(run, after: int) -> int | None:
    """Return the next strict close instant using this Run's saved definition."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return None
    day = after // SECONDS_PER_DAY
    closes = [day * SECONDS_PER_DAY + window["end_seconds"]
              for window in windows.values()]
    next_close = min((close for close in closes if close > after), default=None)
    if next_close is not None:
        return next_close
    return (day + 1) * SECONDS_PER_DAY + min(
        window["end_seconds"] for window in windows.values()
    )


def next_meal_service_open_after(run, after: int) -> int | None:
    """Return the next strict opening instant using this Run's saved definition."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return None
    day = after // SECONDS_PER_DAY
    openings = [day * SECONDS_PER_DAY + window["start_seconds"]
                for window in windows.values()]
    next_opening = min((opening for opening in openings if opening > after), default=None)
    if next_opening is not None:
        return next_opening
    return (day + 1) * SECONDS_PER_DAY + min(
        window["start_seconds"] for window in windows.values()
    )


def meal_service_wait_deadline(run, at: int) -> int | None:
    """Return the next opening when it is known and no more than one hour away."""
    if meal_windows_for_run(run) is None or is_meal_service_open_at(run, at):
        return None
    opening = next_meal_service_open_after(run, at)
    if opening is None or opening - at > MAX_MEAL_SERVICE_WAIT_SECONDS:
        return None
    return opening


def meal_service_window_at(run, at: int):
    """Return the active saved service window and its absolute boundaries."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return None
    day_start = at - at % SECONDS_PER_DAY
    second_of_day = at - day_start
    for name, window in windows.items():
        if window["start_seconds"] <= second_of_day < window["end_seconds"]:
            return (MealWindowName(name), day_start + window["start_seconds"],
                    day_start + window["end_seconds"])
    return None


def next_meal_service_window_after(run, at: int):
    """Return the next saved service window after this time, including tomorrow."""
    from world.scenario_contract import SECONDS_PER_DAY

    windows = meal_windows_for_run(run)
    if windows is None:
        return None
    day_start = at - at % SECONDS_PER_DAY
    openings = [
        (day_start + day_offset * SECONDS_PER_DAY + window["start_seconds"],
         MealWindowName(name), window["end_seconds"])
        for day_offset in (0, 1)
        for name, window in windows.items()
    ]
    next_opening = min((item for item in openings if item[0] > at), default=None)
    if next_opening is None:
        return None
    opening_at, name, close_seconds = next_opening
    return name, opening_at, opening_at - (opening_at % SECONDS_PER_DAY) + close_seconds


def guest_meal_opportunity_attention_at(run, person_code: str, service_window,
                                        window_start: int, window_end: int) -> int:
    """Choose a stable individual reconsideration instant in the first hour."""
    from world.v3.seeded_draws import stable_integer

    duration = window_end - window_start
    span = min(MEAL_OPPORTUNITY_ATTENTION_SPAN_SECONDS, duration)
    day = window_start // 86_400
    offset = stable_integer(
        run.seed, person_code, "guest-meal-window-attention-v1",
        f"day-{day}-{MealWindowName(service_window).value}", span,
    )
    return window_start + offset


def guest_pre_service_meal_attention_at(run, person_code: str, service_window,
                                        opening_at: int, lead_seconds: int) -> int:
    """Choose one stable person-specific attention boundary in the pre-open lead."""
    from world.v3.seeded_draws import stable_integer

    if lead_seconds <= 0:
        raise ValueError("pre-service attention lead must be positive")
    start = opening_at - lead_seconds
    day = opening_at // SECONDS_PER_DAY
    offset = stable_integer(
        run.seed, person_code, PRE_SERVICE_ATTENTION_PURPOSE,
        f"day-{day}-{MealWindowName(service_window).value}", lead_seconds,
    )
    return start + offset
