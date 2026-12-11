from decimal import Decimal

from django.test import SimpleTestCase, TestCase

from world.codex import StaffJobName, TraitName
from world.meal_capacity import (normalize_meal_preparation_seconds,
                                 normalize_meal_slot_capacity, seeded_cooking_skill)
from world.scenario import create_storm_hotel_run


class MealPreparationSettingsTests(SimpleTestCase):
    def test_slot_capacity_and_preparation_duration_accept_only_declared_values(self):
        self.assertEqual(normalize_meal_slot_capacity(1), 1)
        self.assertEqual(normalize_meal_slot_capacity(6), 6)
        self.assertEqual(normalize_meal_preparation_seconds(600), 600)
        self.assertEqual(normalize_meal_preparation_seconds(1200), 1200)

        for invalid in (0, 5, 7, True, "2"):
            with self.subTest(slot_capacity=invalid), self.assertRaises(ValueError):
                normalize_meal_slot_capacity(invalid)
        for invalid in (0, 300, 1800, True, "900"):
            with self.subTest(preparation_seconds=invalid), self.assertRaises(ValueError):
                normalize_meal_preparation_seconds(invalid)

    def test_seeded_skill_is_person_scoped_and_reproducible(self):
        first = seeded_cooking_skill(12345, "staff-cook-1")

        self.assertEqual(first, seeded_cooking_skill(12345, "staff-cook-1"))
        self.assertNotEqual(first, seeded_cooking_skill(12346, "staff-cook-1"))
        self.assertNotEqual(first, seeded_cooking_skill(12345, "staff-cook-2"))
        self.assertGreaterEqual(first, Decimal("0"))
        self.assertLessEqual(first, Decimal("1"))


class CookSkillProfileTests(TestCase):
    def test_skill_is_seeded_but_does_not_change_fixed_capacity_experiment(self):
        control = create_storm_hotel_run(
            person_count=20, seed=733_021, meal_slot_capacity=1, meal_preparation_seconds=600,
        )
        candidate = create_storm_hotel_run(
            person_count=20, seed=733_021, meal_slot_capacity=3, meal_preparation_seconds=1200,
        )

        self.assertEqual(control.meal_slot_capacity, 1)
        self.assertEqual(candidate.meal_slot_capacity, 3)
        for control_person in control.people.order_by("code"):
            candidate_person = candidate.people.get(code=control_person.code)
            skill_name = TraitName.COOKING_SKILL.value
            expected_skill = control_person.job_code == StaffJobName.COOK.value
            self.assertEqual(skill_name in control_person.traits, expected_skill)
            self.assertEqual(skill_name in candidate_person.traits, expected_skill)
            self.assertEqual(
                {key: value for key, value in control_person.traits.items() if key != skill_name},
                {key: value for key, value in candidate_person.traits.items() if key != skill_name},
            )
            if expected_skill:
                self.assertEqual(control_person.traits[skill_name], candidate_person.traits[skill_name])
