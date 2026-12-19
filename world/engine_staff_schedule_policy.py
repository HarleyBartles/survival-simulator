"""Pure staff schedule policy projections used by the simulation engine."""

from world.codex import (STAFF_SCHEDULE_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         StaffDutyStateName, StaffScheduleEventName, StaffScheduleName,
                         staff_duty_context)
from world.scenario_contract import SECONDS_PER_DAY


def _break_window(schedule_code, schedule, staff_break_windows=None):
    if staff_break_windows is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    schedule_name = StaffScheduleName(schedule_code)
    override = staff_break_windows.get(schedule_name, staff_break_windows.get(schedule_name.value))
    if override is None:
        return schedule.break_start_seconds, schedule.break_end_seconds
    if isinstance(override, dict):
        return override["start_seconds"], override["end_seconds"]
    return override.start_seconds, override.end_seconds


def _staff_schedule_transitions(people, now, staff_break_windows=None, include_current=False):
    day_start = now - (now % SECONDS_PER_DAY)
    transitions = []
    for person in people:
        if person.get("role") != "staff" or not person.get("staff_schedule_code"):
            continue
        schedule = STAFF_SCHEDULE_DEFINITIONS[StaffScheduleName(person["staff_schedule_code"])]
        shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
        break_start, break_end = _break_window(person["staff_schedule_code"], schedule,
                                               staff_break_windows)
        daily_transitions = (
            (shift.end_seconds, StaffScheduleEventName.SHIFT_ENDED),
            (break_end, StaffScheduleEventName.BREAK_CLOSED),
            (shift.start_seconds, StaffScheduleEventName.SHIFT_STARTED),
            (break_start, StaffScheduleEventName.BREAK_OPENED),
        )
        for clock_time, event_name in daily_transitions:
            due_at = day_start + clock_time
            if due_at < now or (due_at == now and not include_current):
                due_at += SECONDS_PER_DAY
            transitions.append((due_at, person["id"], event_name.value,
                                person["staff_schedule_code"]))
    return transitions


def _staff_is_on_shift(person, simulation_time, staff_break_windows=None):
    schedule_code = person.get("staff_schedule_code")
    if person.get("role") != "staff" or not schedule_code:
        return False
    _, duty_state, _ = staff_duty_context(schedule_code, simulation_time, staff_break_windows)
    return duty_state != StaffDutyStateName.OFF_SHIFT
