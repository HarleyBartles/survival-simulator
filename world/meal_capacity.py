"""Typed meal-study values and reproducible person-specific cooking ability."""

from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import random

from world.scenario_contract import (MEAL_PREPARATION_DURATION_OPTIONS_SECONDS,
                                     MEAL_SLOT_CAPACITY_VALUES)


_SKILL_SEED_DOMAIN = "survival-simulator:cooking-skill:v1"


def normalize_meal_slot_capacity(value):
    if type(value) is not int or value not in MEAL_SLOT_CAPACITY_VALUES:
        raise ValueError(f"meal slot capacity must be one of {MEAL_SLOT_CAPACITY_VALUES}")
    return value


def normalize_meal_preparation_seconds(value):
    if type(value) is not int or value not in MEAL_PREPARATION_DURATION_OPTIONS_SECONDS:
        raise ValueError(
            "meal preparation duration must be one of "
            f"{MEAL_PREPARATION_DURATION_OPTIONS_SECONDS} seconds"
        )
    return value


def seeded_cooking_skill(run_seed, person_code):
    """Return a stable, person-specific normalized skill without consuming other RNG streams."""
    if type(run_seed) is not int or run_seed < 0:
        raise ValueError("run seed must be a non-negative integer")
    if not isinstance(person_code, str) or not person_code:
        raise ValueError("cook person code must be a non-empty string")
    digest = sha256(f"{_SKILL_SEED_DOMAIN}:{run_seed}:{person_code}".encode("utf-8")).digest()
    sampled = random.Random(int.from_bytes(digest[:8], "big")).random()
    return Decimal(str(sampled)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
