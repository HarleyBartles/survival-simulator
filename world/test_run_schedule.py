from django.test import SimpleTestCase

from world.codex import (MealWindowName, StaffDutyStateName, StaffScheduleName,
                         staff_duty_context)
from world.run_schedule import resolve_run_schedule


class RunScheduleTests(SimpleTestCase):
    def test_omitted_schedule_resolves_to_the_normal_hotel_day(self):
        schedule = resolve_run_schedule()

        self.assertEqual(schedule.pre_service_meal_wait_lead_seconds, 3_600)

        self.assertEqual(
            {name.value: (item.start_seconds, item.end_seconds)
             for name, item in schedule.meal_windows.items()},
            {"breakfast": (7 * 3600, 10 * 3600),
             "lunch": (12 * 3600, 14 * 3600),
             "dinner": (18 * 3600, 20 * 3600)},
        )

    def test_pre_service_wait_lead_is_a_validated_run_setting(self):
        for lead in (0, 900, 1_800, 3_600):
            with self.subTest(lead=lead):
                schedule = resolve_run_schedule({"pre_service_meal_wait_lead_seconds": lead})
                self.assertEqual(schedule.pre_service_meal_wait_lead_seconds, lead)

        for invalid in (-1, 1, 901, 1_801, 3_601, 900.0, True):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, "invalid run schedule"):
                    resolve_run_schedule({"pre_service_meal_wait_lead_seconds": invalid})
        self.assertEqual(
            (schedule.staff_breaks[StaffScheduleName.OVERNIGHT_COOK_LATE].start_seconds,
             schedule.staff_breaks[StaffScheduleName.OVERNIGHT_COOK_LATE].end_seconds),
            (21 * 3600, 22 * 3600),
        )

    def test_study_schedule_uses_run_overrides_and_the_24_hour_endpoint(self):
        schedule = resolve_run_schedule({
            "meal_windows": {
                "dinner": {"start_seconds": 20 * 3600, "end_seconds": 22 * 3600},
            },
            "staff_breaks": {
                "overnight_cook_early": {"start_seconds": 22 * 3600, "end_seconds": 23 * 3600},
                "overnight_cook_late": {"start_seconds": 23 * 3600, "end_seconds": 24 * 3600},
            },
        })

        self.assertEqual((schedule.meal_windows[MealWindowName.DINNER].start_seconds,
                          schedule.meal_windows[MealWindowName.DINNER].end_seconds),
                         (20 * 3600, 22 * 3600))
        late_break = schedule.staff_breaks[StaffScheduleName.OVERNIGHT_COOK_LATE]
        self.assertEqual((late_break.start_seconds, late_break.end_seconds), (23 * 3600, 86_400))

    def test_both_overnight_cooks_are_on_shift_through_the_shifted_dinner(self):
        schedule = resolve_run_schedule({
            "meal_windows": {
                "dinner": {"start_seconds": 20 * 3600, "end_seconds": 22 * 3600},
            },
            "staff_breaks": {
                "overnight_cook_early": {"start_seconds": 22 * 3600, "end_seconds": 23 * 3600},
                "overnight_cook_late": {"start_seconds": 23 * 3600, "end_seconds": 24 * 3600},
            },
        })

        for instant in (20 * 3600, 21 * 3600 + 59 * 60 + 59):
            for cook in (StaffScheduleName.OVERNIGHT_COOK_EARLY,
                         StaffScheduleName.OVERNIGHT_COOK_LATE):
                with self.subTest(instant=instant, cook=cook):
                    _, duty_state, _ = staff_duty_context(cook, instant, schedule.staff_breaks)
                    self.assertEqual(duty_state, StaffDutyStateName.ON_SHIFT)

    def test_meal_window_cannot_straddle_bootstrap_handoff(self):
        with self.assertRaisesRegex(ValueError, "wholly to bootstrap or live simulation"):
            resolve_run_schedule({
                "meal_windows": {
                    "dinner": {"start_seconds": 17 * 3600, "end_seconds": 19 * 3600},
                },
            })

    def test_bootstrap_meal_cannot_close_at_exclusive_handoff(self):
        with self.assertRaisesRegex(ValueError, "wholly to bootstrap or live simulation"):
            resolve_run_schedule({
                "meal_windows": {
                    "dinner": {"start_seconds": 16 * 3600, "end_seconds": 18 * 3600},
                },
            })

    def test_pre_handoff_staff_break_cannot_be_overridden_in_this_slice(self):
        with self.assertRaisesRegex(ValueError, "overrides must start at or after 18:00"):
            resolve_run_schedule({
                "staff_breaks": {
                    "day_manager": {"start_seconds": 12 * 3600, "end_seconds": 13 * 3600},
                },
            })

    def test_manager_break_may_overlap_lunch_without_invalidating_cook_coverage(self):
        schedule = resolve_run_schedule()

        lunch = schedule.meal_windows[MealWindowName.LUNCH]
        manager_break = schedule.staff_breaks[StaffScheduleName.DAY_MANAGER]
        self.assertLess(manager_break.start_seconds, lunch.end_seconds)
        self.assertGreater(manager_break.end_seconds, lunch.start_seconds)

    def test_cook_break_cannot_overlap_a_meal_window(self):
        with self.assertRaisesRegex(ValueError, "cook break cannot overlap"):
            resolve_run_schedule({
                "meal_windows": {
                    "dinner": {"start_seconds": 20 * 3600, "end_seconds": 22 * 3600},
                },
                "staff_breaks": {
                    "overnight_cook_early": {"start_seconds": 20 * 3600, "end_seconds": 21 * 3600},
                },
            })

    def test_schedule_times_must_be_strict_integers(self):
        with self.assertRaisesRegex(ValueError, "invalid run schedule"):
            resolve_run_schedule({
                "meal_windows": {
                    "dinner": {"start_seconds": 20 * 3600 + 0.0, "end_seconds": 22 * 3600},
                },
            })
