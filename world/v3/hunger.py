"""Stable per-person hunger profile and exact time-growth arithmetic."""

from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import re


DRAW_VERSION = "v1"
INITIAL_PROFILE_OCCURRENCE = "initial-guest"
GROWTH_MIN = Decimal("0.04000")
GROWTH_MAX = Decimal("0.07000")
GROWTH_STEP = Decimal("0.00001")
TOLERANCE_MIN = Decimal("0.250")
TOLERANCE_MAX = Decimal("0.550")
TOLERANCE_STEP = Decimal("0.001")
HUNGER_QUANTUM = Decimal("0.001")
HUNGER_MILLI_DENOMINATOR = 360_000
GROWTH_RATE_SCALE = 100_000
_SAFE_IDENTITY = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class HungerProfile:
    growth_per_hour: Decimal
    tolerance: Decimal


def _stable_integer(seed: int, subject: str, purpose: str, occurrence: str,
                    span: int) -> int:
    """Map a canonical identity to an unbiased integer in ``range(span)``.

    The SHA-256 key is ASCII, pipe-delimited and versioned. Rejection sampling
    avoids modulo bias; retry identity is the final numeric component.
    """
    if span < 1:
        raise ValueError("stable draw span must be positive")
    for attempt in range(1_000):
        key = (f"survival-simulator|v3|draw|{DRAW_VERSION}|{seed}|{subject}|"
               f"{purpose}|{occurrence}|{attempt}")
        if any(not _SAFE_IDENTITY.fullmatch(part) for part in (subject, purpose, occurrence)):
            raise ValueError("stable draw identity components must use safe ASCII characters")
        sample = int.from_bytes(sha256(key.encode("ascii")).digest()[:8], "big")
        limit = (1 << 64) - ((1 << 64) % span)
        if sample < limit:
            return sample % span
    raise RuntimeError("stable draw rejection limit exceeded")


def _draw_decimal(seed: int, subject: str, purpose: str, occurrence: str,
                  minimum: Decimal, maximum: Decimal, step: Decimal) -> Decimal:
    span = int((maximum - minimum) / step) + 1
    return minimum + step * _stable_integer(seed, subject, purpose, occurrence, span)


def profile_for(seed: int, person_code: str, *, occurrence: str = INITIAL_PROFILE_OCCURRENCE) -> HungerProfile:
    """Return persisted pressure attributes from a purpose-scoped person draw."""
    return HungerProfile(
        growth_per_hour=_draw_decimal(
            seed, person_code, "hunger-growth-per-hour", occurrence,
            GROWTH_MIN, GROWTH_MAX, GROWTH_STEP,
        ),
        tolerance=_draw_decimal(
            seed, person_code, "hunger-tolerance", occurrence,
            TOLERANCE_MIN, TOLERANCE_MAX, TOLERANCE_STEP,
        ),
    )


def effective_hunger(hunger: Decimal, remainder: Decimal) -> Decimal:
    return (Decimal(hunger)
            + Decimal(int(remainder or 0)) / Decimal(HUNGER_MILLI_DENOMINATOR * 1_000))


def grow_hunger(hunger: Decimal, remainder: Decimal, growth_per_hour: Decimal,
                elapsed_seconds: int) -> tuple[Decimal, Decimal]:
    """Advance pressure exactly across short and long durable time boundaries."""
    if elapsed_seconds < 0:
        raise ValueError("hunger cannot advance across negative time")
    if elapsed_seconds == 0:
        return Decimal(hunger), Decimal(remainder or 0)
    rate_units = int(Decimal(growth_per_hour) * GROWTH_RATE_SCALE)
    if Decimal(rate_units) / GROWTH_RATE_SCALE != Decimal(growth_per_hour):
        raise ValueError("persisted hunger rate must use the stable five-place scale")
    old_milli = int(Decimal(hunger) * 1_000)
    total_numerator = int(remainder or 0) + rate_units * elapsed_seconds
    increased_milli, new_remainder = divmod(total_numerator, HUNGER_MILLI_DENOMINATOR)
    if old_milli + increased_milli >= 1_000:
        return Decimal("1.000"), 0
    return Decimal(old_milli + increased_milli) / 1_000, new_remainder


def seconds_until_tolerance(hunger: Decimal, remainder: Decimal,
                            tolerance: Decimal, growth_per_hour: Decimal) -> int | None:
    """Return the first integer second at which effective hunger reaches tolerance."""
    threshold_milli = int(Decimal(tolerance) * 1_000)
    current_numerator = int(Decimal(hunger) * 1_000) * HUNGER_MILLI_DENOMINATOR + int(remainder or 0)
    distance_numerator = threshold_milli * HUNGER_MILLI_DENOMINATOR - current_numerator
    if distance_numerator <= 0:
        return 0
    rate_units = int(Decimal(growth_per_hour) * GROWTH_RATE_SCALE)
    if rate_units <= 0:
        return None
    return (distance_numerator + rate_units - 1) // rate_units


def guest_hunger_choice_due(person, at: int) -> bool:
    tolerance = getattr(person, "hunger_tolerance", None)
    if tolerance is None:
        return False
    deferral = (person.pressure_deferrals or {}).get("hunger", {})
    review_at = deferral.get("review_at")
    return (effective_hunger(person.hunger, person.hunger_growth_remainder) >= tolerance
            and (review_at is None or review_at <= at))


def next_guest_hunger_boundary(person, at: int) -> int | None:
    """Find this guest's next threshold crossing or deferred review boundary."""
    tolerance = getattr(person, "hunger_tolerance", None)
    growth_rate = getattr(person, "hunger_growth_per_hour", None)
    if tolerance is None or growth_rate is None:
        return None
    deferral = (person.pressure_deferrals or {}).get("hunger", {})
    review_at = deferral.get("review_at")
    if review_at is not None and review_at > at:
        return int(review_at)
    if guest_hunger_choice_due(person, at):
        return None
    seconds = seconds_until_tolerance(
        person.hunger, person.hunger_growth_remainder, tolerance, growth_rate,
    )
    return at + seconds if seconds is not None else None


def staff_hunger_choice_due(person, at: int) -> bool:
    """Whether due staff hunger falls in a break or off-shift window."""
    if not guest_hunger_choice_due(person, at):
        return False
    from world.codex import StaffDutyStateName, staff_duty_context
    _, duty_state, _ = staff_duty_context(person.staff_schedule_code, at)
    return duty_state in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT)


def next_staff_hunger_boundary(person, at: int) -> int | None:
    """Find the first hunger review that coincides with an eligible staff window."""
    from world.codex import (
        StaffDutyStateName, STAFF_SHIFT_DEFINITIONS, staff_duty_context,
    )

    if person.hunger_tolerance is None or person.hunger_growth_per_hour is None:
        return None
    crossing = next_guest_hunger_boundary(person, at)
    if crossing is None:
        if staff_hunger_choice_due(person, at):
            return None
        crossing = at
    schedule, _, _ = staff_duty_context(person.staff_schedule_code, at)
    shift = STAFF_SHIFT_DEFINITIONS[schedule.shift]
    day_start = at - at % 86_400
    boundaries = {crossing}
    for day_offset in range(4):
        base = day_start + day_offset * 86_400
        boundaries.update((base + shift.start_seconds, base + shift.end_seconds,
                           base + schedule.break_start_seconds,
                           base + schedule.break_end_seconds))
    for candidate in sorted(boundary for boundary in boundaries if boundary >= crossing):
        _, duty_state, _ = staff_duty_context(person.staff_schedule_code, candidate)
        if duty_state in (StaffDutyStateName.BREAK_AVAILABLE, StaffDutyStateName.OFF_SHIFT):
            return candidate if candidate > at else None
    return None


def sync_person_hunger_timers(runtime, run) -> None:
    """Project eligible guest and staff crossings and deferral reviews into SimPy."""
    from world.models import Person, V3RestaurantOrder

    active_order_people = set(run.v3_restaurant_orders.filter(
        status__in=(V3RestaurantOrder.Status.TRAVELLING,
                    V3RestaurantOrder.Status.RETURNING,
                    V3RestaurantOrder.Status.WAIT_CHOICE,
                    V3RestaurantOrder.Status.WAITING,
                    V3RestaurantOrder.Status.SEATED,
                    V3RestaurantOrder.Status.PREPARING,
                    V3RestaurantOrder.Status.READY,
                    V3RestaurantOrder.Status.EATING),
    ).values_list("person_id", flat=True))
    active_sleepers = set(run.v3_sleep_episodes.filter(
        status__in=("travelling", "sleeping"),
    ).values_list("person_id", flat=True))
    timers = {}
    for person in run.people.exclude(hunger_growth_per_hour__isnull=True).order_by("code"):
        if person.pk in active_order_people or person.pk in active_sleepers:
            continue
        due_at = (next_guest_hunger_boundary(person, run.simulation_time)
                  if person.role == Person.Role.GUEST
                  else next_staff_hunger_boundary(person, run.simulation_time)
                  if person.role == Person.Role.STAFF else None)
        if due_at is not None and due_at > run.simulation_time:
            timers[person.pk] = due_at
    runtime.replace_person_hunger_timers(timers)
