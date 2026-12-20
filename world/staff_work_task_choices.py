"""Compatibility facade for the staff-work task-choice operation."""

from world.staff_work.task_choices import (
    StaffWorkTaskChoiceCollaborators,
    StaffWorkTaskChoiceResult,
    apply_staff_work_task_choice,
)

__all__ = [
    "StaffWorkTaskChoiceCollaborators",
    "StaffWorkTaskChoiceResult",
    "apply_staff_work_task_choice",
]
