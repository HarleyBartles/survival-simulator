"""Seeded guest boredom profiles and exact awake-time pressure arithmetic."""

from dataclasses import dataclass
from decimal import Decimal

from world.v3.seeded_draws import draw_decimal


PROFILE_OCCURRENCE = "initial-guest"
GROWTH_MIN = Decimal("0.04500")
GROWTH_MAX = Decimal("0.05500")
GROWTH_STEP = Decimal("0.00001")
RATE_SCALE = 100_000
PRESSURE_SCALE = 1_000
REMAINDER_DENOMINATOR = 360_000
THRESHOLD = Decimal("0.450")


@dataclass(frozen=True)
class RecreationProfile:
    growth_per_hour: Decimal


def profile_for(seed: int, person_code: str,
                *, occurrence: str = PROFILE_OCCURRENCE) -> RecreationProfile:
    """Return a stable per-person rate near the provisional codex rate."""
    return RecreationProfile(draw_decimal(
        seed, person_code, "recreation-growth-per-hour", occurrence,
        GROWTH_MIN, GROWTH_MAX, GROWTH_STEP,
    ))


def effective_recreation(recreation: Decimal, remainder: int) -> Decimal:
    return Decimal(recreation) + Decimal(int(remainder or 0)) / Decimal(
        REMAINDER_DENOMINATOR * PRESSURE_SCALE,
    )


def grow_recreation(recreation: Decimal, remainder: int,
                    growth_per_hour: Decimal,
                    awake_seconds: int) -> tuple[Decimal, int]:
    """Accrue exact growth over awake seconds using a persisted integer remainder."""
    if awake_seconds < 0:
        raise ValueError("recreation cannot advance across negative time")
    if awake_seconds == 0:
        return Decimal(recreation), int(remainder or 0)
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    if Decimal(rate_units) / RATE_SCALE != Decimal(growth_per_hour):
        raise ValueError("persisted recreation rate must use the stable five-place scale")
    if not GROWTH_MIN <= Decimal(growth_per_hour) <= GROWTH_MAX:
        raise ValueError("persisted recreation rate is outside the provisional profile band")
    old_milli = int(Decimal(recreation) * PRESSURE_SCALE)
    increased_milli, next_remainder = divmod(
        int(remainder or 0) + rate_units * awake_seconds,
        REMAINDER_DENOMINATOR,
    )
    if old_milli + increased_milli >= PRESSURE_SCALE:
        return Decimal("1.000"), 0
    return Decimal(old_milli + increased_milli) / PRESSURE_SCALE, next_remainder


def seconds_until_threshold(recreation: Decimal, remainder: int,
                            growth_per_hour: Decimal,
                            threshold: Decimal = THRESHOLD) -> int | None:
    """Return the first integer awake second at or above the pressure threshold."""
    current = (int(Decimal(recreation) * PRESSURE_SCALE) * REMAINDER_DENOMINATOR
               + int(remainder or 0))
    target = int(Decimal(threshold) * PRESSURE_SCALE) * REMAINDER_DENOMINATOR
    distance = target - current
    if distance <= 0:
        return 0
    rate_units = int(Decimal(growth_per_hour) * RATE_SCALE)
    if rate_units <= 0:
        return None
    return (distance + rate_units - 1) // rate_units


def next_guest_recreation_boundary(person, at: int) -> int | None:
    rate = getattr(person, "recreation_growth_per_hour", None)
    if rate is None:
        return None
    deferral = (person.pressure_deferrals or {}).get("recreation", {})
    review_at = deferral.get("review_at")
    if review_at is not None and int(review_at) > at:
        return int(review_at)
    if effective_recreation(person.recreation, person.recreation_growth_remainder) >= THRESHOLD:
        return None
    seconds = seconds_until_threshold(
        person.recreation, person.recreation_growth_remainder, rate,
    )
    return at + seconds if seconds is not None else None


def sync_person_recreation_timers(runtime, run) -> None:
    """Project due supported pressure and deferral reviews into the Run runtime."""
    from world.models import (
        Person, V3CookReturnJourney, V3GuestCheckIn, V3HousekeepingVisit,
        V3RestaurantOrder, V3SleepEpisode,
    )
    from world.scenarios.manifest import (
        run_supports_first_hotel_guest_recreation_growth,
        run_supports_first_hotel_staff_recreation,
    )

    if not (run_supports_first_hotel_guest_recreation_growth(run)
            or run_supports_first_hotel_staff_recreation(run)):
        runtime.replace_person_recreation_timers({})
        return
    sleeping = set(V3SleepEpisode.objects.filter(
        run=run, status=V3SleepEpisode.Status.SLEEPING,
    ).values_list("person_id", flat=True))
    working = set(V3RestaurantOrder.objects.filter(
        run=run, status=V3RestaurantOrder.Status.PREPARING,
        cook__isnull=False,
    ).values_list("cook_id", flat=True))
    working.update(V3CookReturnJourney.objects.filter(
        run=run, status=V3CookReturnJourney.Status.TRAVELLING,
    ).values_list("cook_id", flat=True))
    working.update(V3GuestCheckIn.objects.filter(
        run=run, status__in=(V3GuestCheckIn.Status.TRAVELLING,
                            V3GuestCheckIn.Status.SERVICING),
        receptionist__isnull=False,
    ).values_list("receptionist_id", flat=True))
    working.update(V3HousekeepingVisit.objects.filter(
        run=run, status__in=(V3HousekeepingVisit.Status.TRAVELLING,
                            V3HousekeepingVisit.Status.ACCESS_PENDING,
                            V3HousekeepingVisit.Status.ENTRY_PERMISSION_PENDING,
                            V3HousekeepingVisit.Status.CLEANING,
                            V3HousekeepingVisit.Status.EXITING,
                            V3HousekeepingVisit.Status.DND_EXITING),
    ).values_list("housekeeper_id", flat=True))
    timers = {}
    for person in run.people.filter(
            role__in=(Person.Role.GUEST, Person.Role.STAFF),
            recreation_growth_per_hour__isnull=False,
    ).order_by("code"):
        if (person.pk in sleeping
                or person.role == Person.Role.STAFF
                and (not run_supports_first_hotel_staff_recreation(run)
                     or person.pk in working)):
            continue
        due_at = next_guest_recreation_boundary(person, run.simulation_time)
        if due_at is not None and due_at > run.simulation_time:
            timers[person.pk] = due_at
    runtime.replace_person_recreation_timers(timers)
