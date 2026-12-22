"""Run-owned SimPy runtime foundation for v3.

SQL projections and committed command boundaries are authoritative. This module
owns the environment lifecycle only; domain processes are added in their own
packages and receive this environment explicitly.
"""

from dataclasses import dataclass
from collections import defaultdict

import simpy


@dataclass(frozen=True)
class RunIdentity:
    run_id: int
    revision: int
    owner_id: str
    fencing_generation: int


class RunRuntime:
    """One environment retained by one fenced Run owner."""

    def __init__(self, identity: RunIdentity, simulation_time: int):
        self.identity = identity
        self.env = simpy.Environment(initial_time=simulation_time)
        self.invalidated = False
        self._due_orders: dict[int, list[int]] = defaultdict(list)

    def advance_to(self, simulation_time: int) -> None:
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if simulation_time < self.env.now:
            raise ValueError("simulation time cannot move backwards")
        self.env.run(until=self.env.timeout(simulation_time - self.env.now))

    def invalidate(self) -> None:
        self.invalidated = True

    def schedule_order(self, order_id: int, due_at: int) -> None:
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if due_at < self.env.now:
            raise ValueError("order due time cannot precede the runtime clock")
        self.env.process(self._order_timer(order_id, due_at))
        # Run SimPy's Initialize event now so its timeout is queued before a
        # later advance_to() queues the boundary stop event at the same time.
        self.env.step()

    def _order_timer(self, order_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_orders[int(self.env.now)].append(order_id)

    def take_due_orders(self, at: int) -> tuple[int, ...]:
        """Return each timer occurrence once after advancing to its boundary."""
        return tuple(self._due_orders.pop(at, ()))
