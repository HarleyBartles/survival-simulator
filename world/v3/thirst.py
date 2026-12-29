"""Seeded personal thirst profiles and exact timer derivation for v3 Runs."""

from dataclasses import dataclass
from decimal import Decimal

from world.v3.seeded_draws import draw_decimal


GROWTH_PER_HOUR = Decimal("0.06000")
THRESHOLD = Decimal("0.250")
PROFILE_OCCURRENCE = "initial-guest"
GROWTH_MIN = Decimal("0.03500")
GROWTH_MAX = Decimal("0.04500")
GROWTH_STEP = Decimal("0.00001")
TOLERANCE_MIN = Decimal("0.220")
TOLERANCE_MAX = Decimal("0.320")
TOLERANCE_STEP = Decimal("0.001")
INITIAL_MIN = Decimal("0.000")
INITIAL_MAX = Decimal("0.050")
INITIAL_STEP = Decimal("0.001")
PRESSURE_SCALE = 1_000
RATE_SCALE = 100_000
REMAINDER_DENOMINATOR = 360_000


@dataclass(frozen=True)
class ThirstProfile:
    growth_per_hour: Decimal
    tolerance: Decimal
    initial_thirst: Decimal


def profile_for(seed: int, person_code: str,
                *, occurrence: str = PROFILE_OCCURRENCE) -> ThirstProfile:
    """Draw thirst attributes from purpose-scoped, stable person keys."""
    return ThirstProfile(
        growth_per_hour=draw_decimal(
            seed, person_code, "thirst-growth-per-hour", occurrence,
            GROWTH_MIN, GROWTH_MAX, GROWTH_STEP,
        ),
        tolerance=draw_decimal(
            seed, person_code, "thirst-tolerance", occurrence,
            TOLERANCE_MIN, TOLERANCE_MAX, TOLERANCE_STEP,
        ),
        initial_thirst=draw_decimal(
            seed, person_code, "initial-thirst", occurrence,
            INITIAL_MIN, INITIAL_MAX, INITIAL_STEP,
        ),
    )


def effective_thirst(thirst: Decimal, remainder: int) -> Decimal:
    return Decimal(thirst) + Decimal(int(remainder or 0)) / Decimal(
        REMAINDER_DENOMINATOR * PRESSURE_SCALE
    )


def grow_thirst(thirst: Decimal, remainder: int, elapsed_seconds: int,
                *, growth_per_hour: Decimal = GROWTH_PER_HOUR) -> tuple[Decimal, int]:
    """Grow thirst at the saved rate with exact second partitioning."""
    if elapsed_seconds < 0:
        raise ValueError("thirst cannot advance across negative time")
    if elapsed_seconds == 0:
        return Decimal(thirst), int(remainder or 0)
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    current_milli = int(Decimal(thirst) * PRESSURE_SCALE)
    increased, next_remainder = divmod(
        int(remainder or 0) + rate_units * elapsed_seconds, REMAINDER_DENOMINATOR,
    )
    if current_milli + increased >= PRESSURE_SCALE:
        return Decimal("1.000"), 0
    return Decimal(current_milli + increased) / PRESSURE_SCALE, next_remainder


def seconds_until_threshold(thirst: Decimal, remainder: int,
                            *, growth_per_hour: Decimal = GROWTH_PER_HOUR,
                            threshold: Decimal = THRESHOLD) -> int | None:
    """Return first integer second at or above the hydration decision threshold."""
    threshold_milli = int(Decimal(threshold) * PRESSURE_SCALE)
    current = int(Decimal(thirst) * PRESSURE_SCALE) * REMAINDER_DENOMINATOR + int(
        remainder or 0
    )
    distance = threshold_milli * REMAINDER_DENOMINATOR - current
    if distance <= 0:
        return 0
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    return (distance + rate_units - 1) // rate_units if rate_units > 0 else None


def next_person_thirst_boundary(person, at: int) -> int | None:
    if person.thirst_growth_per_hour is None or person.thirst_growth_remainder is None:
        return None
    threshold = tolerance_for(person)
    if effective_thirst(person.thirst, person.thirst_growth_remainder) >= threshold:
        return None
    seconds = seconds_until_threshold(
        person.thirst, person.thirst_growth_remainder,
        growth_per_hour=person.thirst_growth_per_hour, threshold=threshold,
    )
    return at + seconds if seconds is not None else None


def tolerance_for(person) -> Decimal:
    """Return the owner's saved water threshold, or the historical fallback."""
    return Decimal(person.thirst_tolerance if person.thirst_tolerance is not None else THRESHOLD)


def sync_person_thirst_timers(runtime, run) -> None:
    """Schedule eligible thirst crossings; sleep suppresses timers, not growth."""
    active_sleepers = set(run.v3_sleep_episodes.filter(
        status__in=("travelling", "sleeping"),
    ).values_list("person_id", flat=True))
    timers = {}
    for person in run.people.exclude(thirst_growth_per_hour__isnull=True).order_by("code"):
        if person.pk in active_sleepers:
            continue
        due_at = next_person_thirst_boundary(person, run.simulation_time)
        if due_at is not None and due_at > run.simulation_time:
            timers[person.pk] = due_at
    runtime.replace_person_thirst_timers(timers)
