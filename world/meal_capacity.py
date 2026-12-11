"""Seeded cook ability and typed meal-batch capacity policies."""

from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
from hashlib import sha256
import random

from world.codex import (MAX_EXPERIMENTAL_MEAL_PORTIONS, STANDARD_MEAL_PORTION_CAP,
                         MealBatchPolicyName)


_SKILL_SEED_DOMAIN = "survival-simulator:cooking-skill:v1"


def normalize_meal_batch_policy(policy):
    try:
        return MealBatchPolicyName(policy)
    except (TypeError, ValueError):
        raise ValueError("meal batch policy is not declared") from None


def seeded_cooking_skill(run_seed, person_code):
    """Return a stable, person-specific normalized skill without consuming other RNG streams."""
    if type(run_seed) is not int or run_seed < 0:
        raise ValueError("run seed must be a non-negative integer")
    if not isinstance(person_code, str) or not person_code:
        raise ValueError("cook person code must be a non-empty string")
    digest = sha256(f"{_SKILL_SEED_DOMAIN}:{run_seed}:{person_code}".encode("utf-8")).digest()
    sampled = random.Random(int.from_bytes(digest[:8], "big")).random()
    return Decimal(str(sampled)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def _normalized_skill(skill):
    try:
        value = Decimal(str(skill))
    except (InvalidOperation, ValueError):
        raise ValueError("cooking skill must be a finite scalar between 0 and 1") from None
    if not value.is_finite() or value < 0 or value > 1:
        raise ValueError("cooking skill must be between 0 and 1")
    return value


def portion_cap_for(policy, skill, max_portions=MAX_EXPERIMENTAL_MEAL_PORTIONS):
    """Resolve the maximum portions for an owned cook task under its run policy."""
    policy = normalize_meal_batch_policy(policy)
    if type(max_portions) is not int or not 1 <= max_portions <= MAX_EXPERIMENTAL_MEAL_PORTIONS:
        raise ValueError(f"task maximum must be between 1 and {MAX_EXPERIMENTAL_MEAL_PORTIONS}")
    if policy == MealBatchPolicyName.FIXED_FOUR:
        return min(STANDARD_MEAL_PORTION_CAP, max_portions)
    if skill is None:
        raise ValueError("skill-based meal batch policy requires a persisted cooking skill")
    normalized = _normalized_skill(skill)
    if policy == MealBatchPolicyName.SKILL_BROAD:
        result = 1 + int((4 * normalized + Decimal("0.5")).to_integral_value(rounding=ROUND_FLOOR))
    else:
        result = 3 + int((2 * normalized + Decimal("0.5")).to_integral_value(rounding=ROUND_FLOOR))
    return min(result, max_portions)


def planning_portions(policy):
    """Return a conservative expected cap used only to open enough cook opportunities."""
    policy = normalize_meal_batch_policy(policy)
    return {
        MealBatchPolicyName.FIXED_FOUR: STANDARD_MEAL_PORTION_CAP,
        MealBatchPolicyName.SKILL_BROAD: 3,
        MealBatchPolicyName.SKILL_CENTERED: 4,
    }[policy]
