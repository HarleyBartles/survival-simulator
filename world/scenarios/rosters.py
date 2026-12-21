"""Pure built-in staff rosters and their validation rules."""

from dataclasses import dataclass, replace

from world.codex import (STAFF_JOB_DEFINITIONS, STAFF_SCHEDULE_DEFINITIONS,
                         STAFF_SHIFT_DEFINITIONS, StaffJobName, StaffScheduleName)
from world.scenarios.contracts import STAFF_SERVICE_COVERAGE_WINDOWS, ScenarioName


MANAGEMENT_COVERAGE_CONTROL_SCENARIO = ScenarioName.MANAGEMENT_COVERAGE_CONTROL.value
MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO = ScenarioName.MANAGEMENT_COVERAGE_EXPERIMENTAL.value
MANAGEMENT_COVERAGE_SCENARIOS = frozenset({MANAGEMENT_COVERAGE_CONTROL_SCENARIO,
                                            MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO})
MANAGEMENT_COVERAGE_PERSON_COUNT = 112


@dataclass(frozen=True)
class StaffRosterMember:
    code: str
    job_code: StaffJobName
    schedule_code: StaffScheduleName
    gender: str
    post_code: str
    supervisor_code: str | None


STAFF_ROSTER = (
    StaffRosterMember("staff-manager", StaffJobName.HOTEL_MANAGER,
                      StaffScheduleName.DAY_MANAGER, "male", "manager-office", None),
    StaffRosterMember("staff-reception", StaffJobName.RECEPTIONIST,
                      StaffScheduleName.DAY_RECEPTIONIST, "female", "reception", "staff-manager"),
    StaffRosterMember("staff-reception-2", StaffJobName.RECEPTIONIST,
                      StaffScheduleName.OVERNIGHT_RECEPTIONIST, "male", "reception", "staff-manager"),
    StaffRosterMember("staff-housekeeping", StaffJobName.HOUSEKEEPER,
                      StaffScheduleName.DAY_HOUSEKEEPER, "male", "corridor-f0", "staff-manager"),
    StaffRosterMember("staff-security-1", StaffJobName.SECURITY_OFFICER,
                      StaffScheduleName.DAY_SECURITY, "male", "security-post", "staff-manager"),
    StaffRosterMember("staff-security-2", StaffJobName.SECURITY_OFFICER,
                      StaffScheduleName.OVERNIGHT_SECURITY, "female", "lobby", "staff-manager"),
    StaffRosterMember("staff-head-chef", StaffJobName.HEAD_CHEF,
                      StaffScheduleName.DAY_HEAD_CHEF, "female", "kitchen", "staff-manager"),
    StaffRosterMember("staff-cook-1", StaffJobName.COOK,
                      StaffScheduleName.DAY_COOK_EARLY, "male", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-2", StaffJobName.COOK,
                      StaffScheduleName.DAY_COOK_LATE, "female", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-3", StaffJobName.COOK,
                      StaffScheduleName.OVERNIGHT_COOK_EARLY, "male", "kitchen", "staff-head-chef"),
    StaffRosterMember("staff-cook-4", StaffJobName.COOK,
                      StaffScheduleName.OVERNIGHT_COOK_LATE, "female", "kitchen", "staff-head-chef"),
)
STAFF_COUNT = len(STAFF_ROSTER)
MINIMUM_PERSON_COUNT = STAFF_COUNT + 1

_DEPUTY_MANAGER = StaffRosterMember(
    "staff-deputy-manager", StaffJobName.DEPUTY_MANAGER,
    StaffScheduleName.OVERNIGHT_DEPUTY, "female", "manager-office", "staff-manager")
_COVERAGE_CONTROL_ROSTER = (*STAFF_ROSTER, _DEPUTY_MANAGER)
_COVERAGE_EXPERIMENTAL_ROSTER = tuple(
    replace(member, schedule_code=StaffScheduleName.COVERAGE_LATE_MANAGER)
    if member.code == "staff-manager" else member
    for member in (*STAFF_ROSTER, replace(
        _DEPUTY_MANAGER, schedule_code=StaffScheduleName.COVERAGE_LATE_DEPUTY))
)
_SCENARIO_STAFF_ROSTERS = {
    MANAGEMENT_COVERAGE_CONTROL_SCENARIO: _COVERAGE_CONTROL_ROSTER,
    MANAGEMENT_COVERAGE_EXPERIMENTAL_SCENARIO: _COVERAGE_EXPERIMENTAL_ROSTER,
}


def staff_roster_for_scenario(scenario):
    return _SCENARIO_STAFF_ROSTERS.get(scenario, STAFF_ROSTER)


def validate_staff_roster(roster=STAFF_ROSTER):
    by_code = {member.code: member for member in roster}
    if len(by_code) != len(roster):
        raise ValueError("staff roster person codes must be unique")
    if any(member.job_code not in STAFF_JOB_DEFINITIONS for member in roster):
        raise ValueError("staff roster contains an unknown job code")
    if any(member.schedule_code not in STAFF_SCHEDULE_DEFINITIONS for member in roster):
        raise ValueError("staff roster contains an unknown schedule code")
    if len({member.schedule_code for member in roster}) != len(roster):
        raise ValueError("each staff member must have a person-specific schedule code")
    for member in roster:
        if STAFF_SCHEDULE_DEFINITIONS[member.schedule_code].job_code != member.job_code:
            raise ValueError(f"staff schedule does not match the job for {member.code}")
    managers = [member for member in roster if member.job_code == StaffJobName.HOTEL_MANAGER]
    if len(managers) != 1 or managers[0].supervisor_code is not None:
        raise ValueError("staff roster must have one unsupervised hotel manager")
    for member in roster:
        if member is managers[0]:
            continue
        supervisor = by_code.get(member.supervisor_code)
        if supervisor is None:
            raise ValueError(f"staff supervisor is missing for {member.code}")
        if member.supervisor_code == member.code:
            raise ValueError(f"staff member cannot supervise themself: {member.code}")
    for member in roster:
        seen = set()
        current = member
        while current.supervisor_code is not None:
            if current.code in seen:
                raise ValueError("staff reporting graph cannot contain a cycle")
            seen.add(current.code)
            current = by_code.get(current.supervisor_code)
            if current is None:
                raise ValueError("staff supervisor is missing from the roster")

    for member in roster:
        if member is managers[0]:
            continue
        supervisor = by_code[member.supervisor_code]
        expected_supervisor = (StaffJobName.HEAD_CHEF if member.job_code == StaffJobName.COOK
                               else StaffJobName.HOTEL_MANAGER)
        if supervisor.job_code != expected_supervisor:
            raise ValueError(f"invalid direct supervisor for {member.code}")
    for _, (window_start, window_end) in STAFF_SERVICE_COVERAGE_WINDOWS:
        on_shift_cooks = []
        for member in roster:
            definition = STAFF_SCHEDULE_DEFINITIONS[member.schedule_code]
            if member.job_code != StaffJobName.COOK:
                continue
            shift = STAFF_SHIFT_DEFINITIONS[definition.shift]
            shift_covers_window = (shift.start_seconds < shift.end_seconds
                                   and shift.start_seconds <= window_start
                                   and shift.end_seconds >= window_end)
            shift_covers_window |= (shift.start_seconds > shift.end_seconds
                                    and (window_start >= shift.start_seconds
                                         or window_end <= shift.end_seconds))
            break_overlaps_window = (definition.break_start_seconds < window_end
                                     and definition.break_end_seconds > window_start)
            if shift_covers_window and not break_overlaps_window:
                on_shift_cooks.append(member)
        if not on_shift_cooks:
            raise ValueError("staff schedules leave a meal-service window without an available cook")
    return roster
