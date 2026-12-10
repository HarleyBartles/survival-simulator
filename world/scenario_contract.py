"""Single source for the storm-hotel bootstrap clock and recipe identity."""

BOOTSTRAP_START = 0
SECONDS_PER_DAY = 24 * 60 * 60
STORM_START = 16 * 60 * 60
LIVE_START = 18 * 60 * 60
BREAKFAST_WINDOW = (7 * 60 * 60, 10 * 60 * 60)
LUNCH_WINDOW = (12 * 60 * 60, 14 * 60 * 60)
MEAL_WINDOWS = (("breakfast", BREAKFAST_WINDOW), ("lunch", LUNCH_WINDOW))
STAFF_SHIFT_ARRIVAL_WINDOW = (9 * 60 * 60, 15 * 60 * 60 + 30 * 60)
STAFF_SERVICE_COVERAGE_WINDOWS = (
    ("breakfast", BREAKFAST_WINDOW),
    ("lunch", LUNCH_WINDOW),
    ("dinner", (18 * 60 * 60, 20 * 60 * 60)),
)
ROOM_VISIT_RESPONSE_WINDOW_SECONDS = 60
BOOTSTRAP_RULESET_ID = "storm-hotel-bootstrap-v7"
