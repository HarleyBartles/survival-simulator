"""Fixed-rate thirst growth and timer derivation for v3 Runs."""

from decimal import Decimal


GROWTH_PER_HOUR = Decimal("0.06000")
THRESHOLD = Decimal("0.250")
PRESSURE_SCALE = 1_000
RATE_SCALE = 100_000
REMAINDER_DENOMINATOR = 360_000


def effective_thirst(thirst: Decimal, remainder: int) -> Decimal:
    return Decimal(thirst) + Decimal(int(remainder or 0)) / Decimal(
        REMAINDER_DENOMINATOR * PRESSURE_SCALE
    )


def grow_thirst(thirst: Decimal, remainder: int, elapsed_seconds: int) -> tuple[Decimal, int]:
    """Grow thirst at 0.06000/hour with exact second partitioning."""
    if elapsed_seconds < 0:
        raise ValueError("thirst cannot advance across negative time")
    if elapsed_seconds == 0:
        return Decimal(thirst), int(remainder or 0)
    rate_units = int(GROWTH_PER_HOUR * RATE_SCALE)
    current_milli = int(Decimal(thirst) * PRESSURE_SCALE)
    increased, next_remainder = divmod(
        int(remainder or 0) + rate_units * elapsed_seconds, REMAINDER_DENOMINATOR,
    )
    if current_milli + increased >= PRESSURE_SCALE:
        return Decimal("1.000"), 0
    return Decimal(current_milli + increased) / PRESSURE_SCALE, next_remainder


def seconds_until_threshold(thirst: Decimal, remainder: int) -> int | None:
    """Return first integer second at or above the hydration decision threshold."""
    threshold_milli = int(THRESHOLD * PRESSURE_SCALE)
    current = int(Decimal(thirst) * PRESSURE_SCALE) * REMAINDER_DENOMINATOR + int(
        remainder or 0
    )
    distance = threshold_milli * REMAINDER_DENOMINATOR - current
    if distance <= 0:
        return 0
    rate_units = int(GROWTH_PER_HOUR * RATE_SCALE)
    return (distance + rate_units - 1) // rate_units if rate_units > 0 else None


def next_person_thirst_boundary(person, at: int) -> int | None:
    if person.thirst_growth_per_hour is None or person.thirst_growth_remainder is None:
        return None
    if effective_thirst(person.thirst, person.thirst_growth_remainder) >= THRESHOLD:
        return None
    seconds = seconds_until_threshold(person.thirst, person.thirst_growth_remainder)
    return at + seconds if seconds is not None else None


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
