from decimal import Decimal

from django.test import SimpleTestCase
from django.test import TestCase

from world.codex import MealBatchPolicyName, StaffJobName, TraitName
from world.bootstrap import simulate_bootstrap_day
from world.meal_capacity import portion_cap_for, planning_portions, seeded_cooking_skill
from world.scenario import create_storm_hotel_run


class MealCapacityPolicyTests(SimpleTestCase):
    def test_policy_curves_use_normalized_skill_and_half_up_anchors(self):
        skill_points = (Decimal("0"), Decimal("0.125"), Decimal("0.5"),
                        Decimal("0.875"), Decimal("1"))

        self.assertEqual(
            [portion_cap_for(MealBatchPolicyName.SKILL_BROAD, skill) for skill in skill_points],
            [1, 2, 3, 5, 5],
        )
        self.assertEqual(
            [portion_cap_for(MealBatchPolicyName.SKILL_CENTERED, skill) for skill in skill_points],
            [3, 3, 4, 5, 5],
        )
        self.assertEqual(portion_cap_for(MealBatchPolicyName.FIXED_FOUR, Decimal("0")), 4)
        self.assertEqual(portion_cap_for(MealBatchPolicyName.FIXED_FOUR, Decimal("1")), 4)

    def test_task_opportunity_planning_preserves_fixed_four_and_limits_skill_oversubscription(self):
        self.assertEqual(planning_portions(MealBatchPolicyName.FIXED_FOUR), 4)
        self.assertEqual(planning_portions(MealBatchPolicyName.SKILL_BROAD), 3)
        self.assertEqual(planning_portions(MealBatchPolicyName.SKILL_CENTERED), 4)

    def test_seeded_skill_is_person_scoped_and_reproducible(self):
        first = seeded_cooking_skill(12345, "staff-cook-1")

        self.assertEqual(first, seeded_cooking_skill(12345, "staff-cook-1"))
        self.assertNotEqual(first, seeded_cooking_skill(12346, "staff-cook-1"))
        self.assertNotEqual(first, seeded_cooking_skill(12345, "staff-cook-2"))
        self.assertGreaterEqual(first, Decimal("0"))
        self.assertLessEqual(first, Decimal("1"))

    def test_policy_rejects_skill_outside_normalized_range(self):
        with self.assertRaisesRegex(ValueError, "between 0 and 1"):
            portion_cap_for(MealBatchPolicyName.SKILL_BROAD, Decimal("1.001"))

    def test_bootstrap_rejects_an_undeclared_meal_batch_policy_even_without_cooks(self):
        with self.assertRaisesRegex(ValueError, "meal batch policy is not declared"):
            simulate_bootstrap_day([], [], [], seed=1, meal_batch_policy="unrecognized")

    def test_skill_policy_requires_a_persisted_cook_skill_but_fixed_four_does_not(self):
        self.assertEqual(portion_cap_for(MealBatchPolicyName.FIXED_FOUR, None), 4)
        with self.assertRaisesRegex(ValueError, "requires a persisted cooking skill"):
            portion_cap_for(MealBatchPolicyName.SKILL_BROAD, None)


class CookSkillProfileTests(TestCase):
    def test_skill_profiles_are_seeded_and_do_not_perturb_other_profile_traits(self):
        fixed = create_storm_hotel_run(person_count=20, seed=733_021,
                                       meal_batch_policy=MealBatchPolicyName.FIXED_FOUR.value)
        study = create_storm_hotel_run(person_count=20, seed=733_021,
                                       meal_batch_policy=MealBatchPolicyName.SKILL_BROAD.value)

        self.assertEqual(fixed.meal_batch_policy, MealBatchPolicyName.FIXED_FOUR.value)
        self.assertEqual(study.meal_batch_policy, MealBatchPolicyName.SKILL_BROAD.value)
        for fixed_person in fixed.people.order_by("code"):
            study_person = study.people.get(code=fixed_person.code)
            skill_name = TraitName.COOKING_SKILL.value
            expected_skill = fixed_person.job_code == StaffJobName.COOK.value
            self.assertEqual(skill_name in fixed_person.traits, expected_skill)
            self.assertEqual(skill_name in study_person.traits, expected_skill)
            self.assertEqual(
                {key: value for key, value in fixed_person.traits.items() if key != skill_name},
                {key: value for key, value in study_person.traits.items() if key != skill_name},
            )
            if expected_skill:
                self.assertEqual(fixed_person.traits[skill_name], study_person.traits[skill_name])
