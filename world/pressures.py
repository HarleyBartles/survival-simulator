"""Shared deterministic arithmetic for normalized simulation pressures."""

from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP


PRESSURE_DECIMAL_PLACES = 12
PRESSURE_QUANTUM = Decimal("0.000000000001")
SECONDS_PER_HOUR = Decimal("3600")


def decimal_value(value):
    """Convert API/JSON numeric values through their decimal spelling."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def clamp_pressure(value):
    """Clamp and round a normalized pressure using the shared precision."""
    return float(pressure_decimal(value))


def pressure_decimal(value):
    """Return a normalized, quantized Decimal suitable for MySQL persistence."""
    return max(Decimal("0"), min(Decimal("1"), decimal_value(value))).quantize(
        PRESSURE_QUANTUM, rounding=ROUND_HALF_UP)


def integrate_pressure(value, rate_per_hour, elapsed_seconds):
    """Apply a signed per-hour pressure rate over elapsed simulation seconds."""
    elapsed = decimal_value(elapsed_seconds)
    rate = decimal_value(rate_per_hour)
    change = rate * elapsed / SECONDS_PER_HOUR
    return clamp_pressure(decimal_value(value) + change)


def seconds_to_threshold(value, threshold, rate_per_hour):
    """Return the first whole second reaching a threshold, or None if not rising."""
    current = decimal_value(value)
    target = decimal_value(threshold)
    rate = decimal_value(rate_per_hour)
    if current >= target or rate <= 0:
        return None
    seconds = (target - current) * SECONDS_PER_HOUR / rate
    whole_seconds = int(seconds.to_integral_value(rounding=ROUND_CEILING))
    return max(1, whole_seconds)
