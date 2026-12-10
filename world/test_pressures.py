from django.test import SimpleTestCase

from world.pressures import integrate_pressure, seconds_to_threshold


class PressureArithmeticTests(SimpleTestCase):
    def test_hourly_growth_is_stable_when_elapsed_time_is_split_into_seconds(self):
        whole_interval = integrate_pressure(0.1, 0.055, 3_600)
        per_second = 0.1
        for _ in range(3_600):
            per_second = integrate_pressure(per_second, 0.055, 1)

        self.assertAlmostEqual(whole_interval, 0.155, places=12)
        self.assertLessEqual(abs(whole_interval - per_second), 0.000000002)

    def test_threshold_time_is_rounded_up_to_first_whole_second(self):
        self.assertEqual(seconds_to_threshold(0.299, 0.3, 0.055), 66)
        self.assertIsNone(seconds_to_threshold(0.3, 0.3, 0.055))
        self.assertIsNone(seconds_to_threshold(0.299, 0.3, -0.055))
