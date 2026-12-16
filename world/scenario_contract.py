"""Single source for the storm-hotel bootstrap clock and recipe identity."""

from enum import StrEnum

BOOTSTRAP_START = 0
SECONDS_PER_DAY = 24 * 60 * 60
STORM_START = 16 * 60 * 60
STORM_START_EVENT_KEY = "storm-start"
LIVE_START = 18 * 60 * 60
BREAKFAST_WINDOW = (7 * 60 * 60, 10 * 60 * 60)
LUNCH_WINDOW = (12 * 60 * 60, 14 * 60 * 60)
DINNER_WINDOW = (18 * 60 * 60, 20 * 60 * 60)
MEAL_WINDOWS = (("breakfast", BREAKFAST_WINDOW), ("lunch", LUNCH_WINDOW), ("dinner", DINNER_WINDOW))
BOOTSTRAP_MEAL_WINDOWS = tuple((name, window) for name, window in MEAL_WINDOWS
                               if window[1] <= LIVE_START)
STAFF_SERVICE_COVERAGE_WINDOWS = MEAL_WINDOWS
MEAL_SLOT_CAPACITY_VALUES = (1, 2, 3, 4, 6)
MEAL_PREPARATION_DURATION_OPTIONS_SECONDS = (10 * 60, 15 * 60, 20 * 60)
ROOM_VISIT_RESPONSE_WINDOW_SECONDS = 60
BOOTSTRAP_RULESET_ID = "storm-hotel-bootstrap-v18"


class ScenarioName(StrEnum):
    STORM_HOTEL = "storm_hotel"
    INJECTED_BREAKFAST_REPORT = "injected_breakfast_report"
    INJECTED_RECEPTION_INQUIRY = "injected_reception_inquiry"
    MANAGEMENT_COVERAGE_CONTROL = "management_coverage_control"
    MANAGEMENT_COVERAGE_EXPERIMENTAL = "management_coverage_experimental"
    RATIO_STAFFED_HOTEL = "ratio_staffed_hotel"
    INJECTED_LOCKED_RESTAURANT_ENTRANCE = "injected_locked_restaurant_entrance"


INJECTED_BREAKFAST_STOCKOUT_AT = SECONDS_PER_DAY + 6 * 60 * 60 + 55 * 60
INJECTED_BREAKFAST_REPORT_AT = SECONDS_PER_DAY + 8 * 60 * 60
INJECTED_RECEPTION_INQUIRY_AT = 20 * 60 * 60
INJECTED_RESTAURANT_ENTRANCE_SECURED_AT = LIVE_START + 30 * 60
INJECTED_RESTAURANT_ENTRANCE_REOPENED_AT = LIVE_START + 2 * 60 * 60
