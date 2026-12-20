"""Stable bootstrap event and opportunity names used by setup generation."""

from enum import StrEnum

from world.codex import StaffScheduleEventName


class BootstrapOpportunityName(StrEnum):
    DAY_OUTING = "day_outing"
    PRE_SHIFT_MEAL = "pre_shift_meal"
    OFFSITE_MEAL = "offsite_meal"
    SKIP_OFFSITE_MEAL = "skip_offsite_meal"


class BootstrapMealWindowName(StrEnum):
    PRE_SHIFT = "pre_shift"


class BootstrapMealEventName(StrEnum):
    REQUESTED = "bootstrap_meal_requested"


class BootstrapChoiceBasisName(StrEnum):
    PRE_SHIFT_HUNGER = "seeded_pre_shift_hunger_choice"


EVENT = {
    "STAY_STARTED": "guest_stay_started",
    "PRIOR_ROUTINE": "prior_day_activity_recorded",
    "CHOICE": "bootstrap_choice_made",
    "ACTIVITY_STARTED": "bootstrap_activity_started",
    "ACTIVITY_COMPLETED": "bootstrap_activity_completed",
    "ACTIVITY_SKIPPED": "bootstrap_activity_skipped",
    "INTENTION_COMPLETED": "bootstrap_intention_completed",
    "INTENTION_UNSUPPORTED": "bootstrap_intention_no_longer_supported",
    "OUTING_STARTED": "guest_day_outing_started",
    "OUTING_RETURNED": "guest_day_outing_returned",
    "CHECKIN_STARTED": "guest_travel_to_hotel_started",
    "CHECKIN_SCHEDULED": "guest_checkin_scheduled",
    "HOTEL_ARRIVAL": "guest_arrived_at_hotel",
    "CHECKIN_COMPLETED": "guest_checkin_completed",
    "STAFF_COMMUTE_STARTED": "staff_commute_started",
    "STAFF_SHIFT_SCHEDULED": "staff_shift_scheduled",
    "STAFF_SHIFT_IN_PROGRESS": "staff_shift_in_progress_at_bootstrap_start",
    "STAFF_HOTEL_ARRIVAL": "staff_arrived_at_hotel",
    "STAFF_OFFSITE_ARRIVAL": "staff_arrived_offsite_after_shift",
    "WEATHER_EXPOSURE": "person_exposed_to_storm_rain",
    "STORM_STARTED": "storm_shelter_started",
    "STAFF_ARRIVED": "staff_arrived_for_shift",
    "STAFF_SHIFT_STARTED": StaffScheduleEventName.SHIFT_STARTED.value,
    "STAFF_SHIFT_ENDED": StaffScheduleEventName.SHIFT_ENDED.value,
    "MEAL_REQUESTED": BootstrapMealEventName.REQUESTED.value,
    "WOKE": "person_woke_for_day",
    "MOVED": "person_moved_during_bootstrap",
}
