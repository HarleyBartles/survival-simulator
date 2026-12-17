"""Validated per-run meal and staff-break schedule configuration."""

from pydantic import Field, StrictInt, model_validator

from world.codex import (MEAL_SERVICE_WINDOWS, STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS, MealWindowName,
                         StaffJobName, StaffScheduleName,
                         DEFAULT_PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS,
                         PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS_OPTIONS,
                         TypedModel)
from world.scenario_contract import LIVE_START, SECONDS_PER_DAY


class ScheduleInterval(TypedModel):
    start_seconds: StrictInt = Field(ge=0, lt=SECONDS_PER_DAY)
    end_seconds: StrictInt = Field(gt=0, le=SECONDS_PER_DAY)

    @model_validator(mode="after")
    def positive_interval(self):
        if self.start_seconds >= self.end_seconds:
            raise ValueError("schedule interval must start before it ends")
        return self


class RunSchedule(TypedModel):
    meal_windows: dict[MealWindowName, ScheduleInterval]
    staff_breaks: dict[StaffScheduleName, ScheduleInterval]
    pre_service_meal_wait_lead_seconds: StrictInt = Field(
        default=DEFAULT_PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS, ge=0,
    )

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.pre_service_meal_wait_lead_seconds not in PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS_OPTIONS:
            raise ValueError("pre-service meal wait lead must be a declared run setting")
        if set(self.meal_windows) != set(MEAL_SERVICE_WINDOWS):
            raise ValueError("run schedule must define every meal-service window exactly once")
        if set(self.staff_breaks) != set(STAFF_SCHEDULE_DEFINITIONS):
            raise ValueError("run schedule must define every staff break exactly once")

        previous_end = None
        for name, interval in self.meal_windows.items():
            default = MEAL_SERVICE_WINDOWS[name]
            if interval.end_seconds - interval.start_seconds != default.end_seconds - default.start_seconds:
                raise ValueError(f"{name.value} duration cannot be changed in this schedule")
            if previous_end is not None and interval.start_seconds < previous_end:
                raise ValueError("meal-service windows cannot overlap or change their declared order")
            previous_end = interval.end_seconds
            bootstrap_owned = interval.end_seconds < LIVE_START
            live_owned = interval.start_seconds >= LIVE_START
            if not (bootstrap_owned or live_owned):
                raise ValueError("meal-service window must belong wholly to bootstrap or live simulation")

        cook_windows = []
        for code, interval in self.staff_breaks.items():
            default = STAFF_SCHEDULE_DEFINITIONS[code]
            if interval.end_seconds - interval.start_seconds != (
                    default.break_end_seconds - default.break_start_seconds):
                raise ValueError(f"{code.value} break duration cannot be changed in this schedule")
            shift = STAFF_SHIFT_DEFINITIONS[default.shift]
            if not _interval_within_shift(interval, shift.start_seconds, shift.end_seconds):
                raise ValueError(f"{code.value} break must fit within its staff shift")
            if default.job_code == StaffJobName.COOK:
                cook_windows.append(interval)

        for meal in self.meal_windows.values():
            for break_window in cook_windows:
                if (break_window.start_seconds < meal.end_seconds
                        and break_window.end_seconds > meal.start_seconds):
                    raise ValueError("a cook break cannot overlap a meal-service window")

        for name, meal in self.meal_windows.items():
            for interval_start in _transition_points(meal, self.staff_breaks):
                if not _available_cook_count(interval_start, self.staff_breaks):
                    raise ValueError(f"no cook is available throughout {name.value} service")
        return self


def _interval_within_shift(interval, shift_start, shift_end):
    if shift_start < shift_end:
        return shift_start <= interval.start_seconds and interval.end_seconds <= shift_end
    return ((interval.start_seconds >= shift_start and interval.end_seconds <= SECONDS_PER_DAY)
            or (interval.start_seconds >= 0 and interval.end_seconds <= shift_end))


def _transition_points(meal, breaks):
    points = {meal.start_seconds}
    for code, definition in STAFF_SCHEDULE_DEFINITIONS.items():
        if definition.job_code != StaffJobName.COOK:
            continue
        shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
        interval = breaks[code]
        points.update(value for value in (shift.start_seconds, shift.end_seconds,
                                         interval.start_seconds, interval.end_seconds)
                      if meal.start_seconds <= value < meal.end_seconds)
    return sorted(points)


def _available_cook_count(clock_time, breaks):
    available = 0
    for code, definition in STAFF_SCHEDULE_DEFINITIONS.items():
        if definition.job_code != StaffJobName.COOK:
            continue
        shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
        on_shift = (shift.start_seconds <= clock_time < shift.end_seconds
                    if shift.start_seconds < shift.end_seconds
                    else clock_time >= shift.start_seconds or clock_time < shift.end_seconds)
        interval = breaks[code]
        on_break = interval.start_seconds <= clock_time < interval.end_seconds
        if on_shift and not on_break:
            available += 1
    return available


def default_run_schedule_data():
    """Return a fresh JSON-ready copy of the normal schedule."""
    return resolve_run_schedule().model_dump(mode="json")


def resolve_run_schedule(overrides=None):
    """Resolve a partial per-run override against today's normal schedule."""
    if overrides is None:
        overrides = {}
    if type(overrides) is not dict:
        raise ValueError("schedule must be an object")
    if set(overrides) - {"meal_windows", "staff_breaks", "pre_service_meal_wait_lead_seconds"}:
        raise ValueError("schedule contains an unknown section")

    meals = {
        name.value: {"start_seconds": item.start_seconds, "end_seconds": item.end_seconds}
        for name, item in MEAL_SERVICE_WINDOWS.items()
    }
    breaks = {
        name.value: {"start_seconds": item.break_start_seconds, "end_seconds": item.break_end_seconds}
        for name, item in STAFF_SCHEDULE_DEFINITIONS.items()
    }
    for section, target in (("meal_windows", meals), ("staff_breaks", breaks)):
        supplied = overrides.get(section, {})
        if type(supplied) is not dict:
            raise ValueError(f"schedule.{section} must be an object")
        for name, value in supplied.items():
            if name not in target:
                raise ValueError(f"schedule.{section} contains an unknown schedule id")
            if type(value) is not dict:
                raise ValueError(f"schedule.{section}.{name} must be an object")
            # A complete run record can be resolved again without treating its
            # unchanged pre-handoff staff breaks as overrides.
            if section == "staff_breaks":
                default = target[name]
                if value != default and value.get("start_seconds", 0) < LIVE_START:
                    raise ValueError("per-run staff-break overrides must start at or after 18:00")
            target[name] = value

    try:
        return RunSchedule.model_validate({
            "meal_windows": meals,
            "staff_breaks": breaks,
            "pre_service_meal_wait_lead_seconds": overrides.get(
                "pre_service_meal_wait_lead_seconds", DEFAULT_PRE_SERVICE_MEAL_WAIT_LEAD_SECONDS,
            ),
        })
    except (TypeError, ValueError) as error:
        raise ValueError(f"invalid run schedule: {error}") from error


def run_schedule_for(run):
    """Validate and return a persisted run schedule, filling legacy empty values with defaults."""
    return resolve_run_schedule(run.schedule or None)


def meal_windows_payload(schedule):
    resolved = schedule if isinstance(schedule, RunSchedule) else RunSchedule.model_validate(schedule)
    return {
        name.value: {
            "label": MEAL_SERVICE_WINDOWS[name].label,
            "start_seconds": interval.start_seconds,
            "end_seconds": interval.end_seconds,
            "meaning": MEAL_SERVICE_WINDOWS[name].meaning,
        }
        for name, interval in resolved.meal_windows.items()
    }


def staff_break_for(schedule, schedule_code):
    code = StaffScheduleName(schedule_code)
    resolved = schedule if isinstance(schedule, RunSchedule) else RunSchedule.model_validate(schedule)
    return resolved.staff_breaks[code]
