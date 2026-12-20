"""Compatibility facade for direct staff-task offer choices."""

from world.staff_work.offer_choices import (
    StaffTaskOfferChoiceResult,
    StaffTaskOfferCollaborators,
    apply_staff_task_offer_choice,
)

__all__ = [
    "StaffTaskOfferChoiceResult",
    "StaffTaskOfferCollaborators",
    "apply_staff_task_offer_choice",
]
