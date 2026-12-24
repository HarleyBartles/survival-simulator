from django.test import SimpleTestCase


class V3MealScheduleTests(SimpleTestCase):
    def test_definition_five_schedule_has_selected_half_open_windows(self):
        from world.v3.meal_schedule import resolve_v3_meal_windows

        windows = resolve_v3_meal_windows()

        self.assertEqual(windows, {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        })

    def test_definition_five_schedule_rejects_overlapping_windows(self):
        from world.v3.meal_schedule import resolve_v3_meal_windows

        overlapping = {
            "breakfast": {"start_seconds": 25_200, "end_seconds": 44_000},
            "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
            "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
        }
        with self.assertRaisesRegex(ValueError, "ordered and nonoverlapping"):
            resolve_v3_meal_windows(overlapping)
