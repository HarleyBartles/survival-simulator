from django.test import SimpleTestCase

from world.codex import StaffScheduleName, StaffWorkName
from world.staff_work import staff_task_fits_schedule_window


class StaffTaskScheduleWindowTests(SimpleTestCase):
    def test_reception_work_finishes_by_break_but_other_work_keeps_shift_rule(self):
        exact_break_tie = 9 * 3_600 + 55 * 60
        one_minute_later = 9 * 3_600 + 56 * 60

        self.assertTrue(staff_task_fits_schedule_window(
            StaffScheduleName.DAY_RECEPTIONIST, exact_break_tie, 0, 300,
            StaffWorkName.RECEPTION_SERVICE,
        ))
        self.assertFalse(staff_task_fits_schedule_window(
            StaffScheduleName.DAY_RECEPTIONIST, one_minute_later, 0, 300,
            StaffWorkName.RECEPTION_SERVICE.value,
        ))
        self.assertTrue(staff_task_fits_schedule_window(
            StaffScheduleName.DAY_COOK_EARLY, one_minute_later, 0, 300,
            StaffWorkName.KITCHEN_PREPARATION,
        ))

    def test_other_work_must_finish_by_the_half_open_shift_end(self):
        before_end = 18 * 3_600 - 2

        self.assertTrue(staff_task_fits_schedule_window(
            StaffScheduleName.DAY_COOK_EARLY, before_end, 0, 2,
            StaffWorkName.KITCHEN_PREPARATION,
        ))
        self.assertFalse(staff_task_fits_schedule_window(
            StaffScheduleName.DAY_COOK_EARLY, before_end, 0, 3,
            StaffWorkName.KITCHEN_PREPARATION,
        ))
