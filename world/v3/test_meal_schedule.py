from django.test import SimpleTestCase
from types import SimpleNamespace


class V3MealScheduleTests(SimpleTestCase):
    def test_next_close_and_exact_close_are_versioned_half_open_boundaries(self):
        from world.v3.meal_schedule import (
            is_meal_service_close_boundary, is_meal_service_open_at,
            next_meal_service_close_after, next_meal_service_open_after,
        )

        run = SimpleNamespace(
            scenario_manifest={"definition_version": "5"},
            v3_configuration={"effective_settings": {
                "meal_service_windows": {
                    "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
                    "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
                    "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
                },
            }},
        )

        self.assertEqual(next_meal_service_close_after(run, 50_400), 79_200)
        self.assertFalse(is_meal_service_close_boundary(run, 79_199))
        self.assertTrue(is_meal_service_close_boundary(run, 79_200))
        self.assertEqual(next_meal_service_close_after(run, 79_200), 118_800)

    def test_legacy_runs_have_no_v3_service_close_boundary(self):
        from world.v3.meal_schedule import (
            is_meal_service_close_boundary, is_meal_service_open_at,
            next_meal_service_close_after, next_meal_service_open_after,
        )

        run = SimpleNamespace(scenario_manifest={"definition_version": "4"},
                              v3_configuration={"effective_settings": {}})
        self.assertIsNone(next_meal_service_close_after(run, 70_000))
        self.assertFalse(is_meal_service_close_boundary(run, 79_200))
        self.assertFalse(is_meal_service_open_at(run, 70_000))
        self.assertIsNone(next_meal_service_open_after(run, 70_000))

    def test_open_window_and_next_opening_use_half_open_local_seconds(self):
        from world.v3.meal_schedule import (
            is_meal_service_open_at, next_meal_service_open_after,
        )

        run = SimpleNamespace(
            scenario_manifest={"definition_version": "5"},
            v3_configuration={"effective_settings": {
                "meal_service_windows": {
                    "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
                    "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
                    "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
                },
            }},
        )

        self.assertTrue(is_meal_service_open_at(run, 25_200))
        self.assertFalse(is_meal_service_open_at(run, 32_400))
        self.assertEqual(next_meal_service_open_after(run, 32_400), 43_200)
        self.assertEqual(next_meal_service_open_after(run, 79_200), 111_600)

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

    def test_closed_window_wait_is_available_only_within_one_simulated_hour(self):
        from world.v3.meal_schedule import meal_service_wait_deadline

        run = SimpleNamespace(
            scenario_manifest={"definition_version": "5"},
            v3_configuration={"effective_settings": {
                "meal_service_windows": {
                    "breakfast": {"start_seconds": 25_200, "end_seconds": 32_400},
                    "lunch": {"start_seconds": 43_200, "end_seconds": 50_400},
                    "dinner": {"start_seconds": 64_800, "end_seconds": 79_200},
                },
            }},
        )

        self.assertEqual(meal_service_wait_deadline(run, 39_600), 43_200)
        self.assertIsNone(meal_service_wait_deadline(run, 39_599))
        self.assertIsNone(meal_service_wait_deadline(run, 50_400))
        self.assertIsNone(meal_service_wait_deadline(run, 79_200))
        self.assertIsNone(meal_service_wait_deadline(run, 79_200 + 1))
