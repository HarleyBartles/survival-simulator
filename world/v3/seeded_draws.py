"""Versioned deterministic draw primitives shared by seeded v3 profiles."""

from decimal import Decimal
from hashlib import sha256
import re


DRAW_VERSION = "v1"
_SAFE_IDENTITY = re.compile(r"^[A-Za-z0-9._-]+$")


def stable_integer(seed: int, subject: str, purpose: str, occurrence: str,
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


def draw_decimal(seed: int, subject: str, purpose: str, occurrence: str,
                 minimum: Decimal, maximum: Decimal, step: Decimal) -> Decimal:
    span = int((maximum - minimum) / step) + 1
    return minimum + step * stable_integer(seed, subject, purpose, occurrence, span)
