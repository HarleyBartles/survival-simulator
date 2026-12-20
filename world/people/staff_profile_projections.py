"""Typed staff identity and operator schedule read projections."""

from world.codex import (STAFF_JOB_DEFINITIONS, STAFF_SHIFT_DEFINITIONS,
                         StaffJobName, StaffProfile, StaffScheduleName,
                         StaffSupervisor, staff_duty_context)
from world.models import Person
from world.run_schedule import run_schedule_for
from world.scenario_contract import LIVE_START, SECONDS_PER_DAY


def _staff_profile(person, simulation_time=LIVE_START, run_schedule=None):
    if person.role != Person.Role.STAFF:
        return None
    job_code = StaffJobName(person.job_code)
    job = STAFF_JOB_DEFINITIONS[job_code]
    supervisor = None
    if job_code == StaffJobName.HOTEL_MANAGER and person.supervisor_id is not None:
        raise ValueError("hotel manager must not have a direct supervisor")
    if job_code != StaffJobName.HOTEL_MANAGER and person.supervisor_id is None:
        raise ValueError("staff member is missing their direct supervisor")
    if person.supervisor_id is not None:
        if person.supervisor.run_id != person.run_id or person.supervisor.role != Person.Role.STAFF:
            raise ValueError("staff reporting links must stay within the same run and staff roster")
        expected_supervisor = (StaffJobName.HEAD_CHEF if job_code == StaffJobName.COOK
                               else StaffJobName.HOTEL_MANAGER)
        supervisor_job = StaffJobName(person.supervisor.job_code)
        if supervisor_job != expected_supervisor:
            raise ValueError("staff direct supervisor does not match the reporting structure")
        if person.supervisor_id == person.pk:
            raise ValueError("staff member cannot report to themself")
        supervisor = StaffSupervisor(id=person.supervisor.code, name=person.supervisor.name,
                                     job_code=supervisor_job)
    profile = StaffProfile(job_code=job_code, title=job.title, department=job.department,
                           reports_to=supervisor)
    if simulation_time is None:
        return profile
    schedule_code = StaffScheduleName(person.staff_schedule_code)
    break_windows = run_schedule.staff_breaks if run_schedule is not None else None
    schedule, duty_state, remaining_shift_seconds = staff_duty_context(
        schedule_code, simulation_time, break_windows,
    )
    return profile.model_copy(update={"schedule_code": schedule_code, "shift_code": schedule.shift,
                                      "duty_state": duty_state,
                                      "remaining_shift_seconds": remaining_shift_seconds,
                                      "break_start_seconds": schedule.break_start_seconds,
                                      "break_end_seconds": schedule.break_end_seconds})


def _staff_profile_payload(person):
    profile = _staff_profile(person, simulation_time=None)
    if profile is None:
        return None
    return profile.model_dump(mode="json")


def _staff_schedule_projection(person, simulation_time, run=None):
    """Operator-only current rota state and the next scheduled break window."""
    if person.role != Person.Role.STAFF:
        return None
    schedule_code = StaffScheduleName(person.staff_schedule_code)
    run_schedule = run_schedule_for(run) if run is not None else None
    schedule, duty_state, remaining_shift_seconds = staff_duty_context(
        schedule_code, simulation_time,
        run_schedule.staff_breaks if run_schedule is not None else None,
    )
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    day_start = simulation_time - simulation_time % SECONDS_PER_DAY
    clock_time = simulation_time % SECONDS_PER_DAY
    break_is_open = schedule.break_start_seconds <= clock_time < schedule.break_end_seconds
    break_day_start = (day_start if break_is_open or clock_time < schedule.break_start_seconds
                       else day_start + SECONDS_PER_DAY)
    return {
        "shift_code": schedule.shift.value,
        "shift_label": shift.label,
        "duty_state": duty_state.value,
        "remaining_shift_seconds": remaining_shift_seconds,
        "break_available": break_is_open,
        "next_break_start": break_day_start + schedule.break_start_seconds,
        "next_break_end": break_day_start + schedule.break_end_seconds,
    }
