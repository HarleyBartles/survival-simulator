"""Typed outcomes at the v3 Run's speculative/committed boundary."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FrozenChoice:
    """An owner-scoped choice packet frozen at one committed revision."""

    person_id: int
    packet: dict[str, Any]


@dataclass(frozen=True)
class BoundaryOutcome:
    """Detached speculative state ready for one atomic durable commit."""

    source_revision: int
    simulation_time: int
    projection: dict[str, Any]
    causal_events: tuple[dict[str, Any], ...] = ()
    frozen_choices: tuple[FrozenChoice, ...] = ()
    receipt: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.source_revision < 0:
            raise ValueError("source_revision must be non-negative")
        if self.simulation_time < 0:
            raise ValueError("simulation_time must be non-negative")
        people = [choice.person_id for choice in self.frozen_choices]
        if len(people) != len(set(people)):
            raise ValueError("a boundary may freeze at most one choice per person")
