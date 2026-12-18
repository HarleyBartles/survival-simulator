"""Shared, non-persistent feasibility rules for typed staff work."""

from world.codex import (StaffWorkName, staff_work_fits_shift,
                         staff_work_fits_shift_and_break)


def staff_task_fits_schedule_window(schedule_code, simulation_time, travel_seconds,
                                   service_seconds, task_code=None, break_windows=None):
    """Whether the task can finish in its current shift window.

    Reception work must also finish before the next scheduled break. Other task
    types retain the existing shift-end rule.
    """
    fits_window = (staff_work_fits_shift_and_break
                   if task_code == StaffWorkName.RECEPTION_SERVICE.value
                   else staff_work_fits_shift)
    return fits_window(schedule_code, simulation_time, travel_seconds,
                       service_seconds, break_windows)
