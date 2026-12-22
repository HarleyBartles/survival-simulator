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
        self._due_housekeeping: dict[int, list[tuple[int, str, int]]] = defaultdict(list)
        self._scheduled_housekeeping: set[tuple[int, str, int]] = set()

    def advance_to(self, simulation_time: int) -> None:
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if simulation_time < self.env.now:
            raise ValueError("simulation time cannot move backwards")
        # SimPy's boundary timeout can fire after the domain timeout but before
        # the process resumed by that timeout. Drain every event at the target
        # timestamp so durable timer callbacks are visible to the commit.
        while self.env.peek() <= simulation_time:
            self.env.step()
        if simulation_time > self.env.now:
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

    def schedule_housekeeping(self, visit_id: int, phase: str, due_at: int) -> None:
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if due_at < self.env.now:
            raise ValueError("housekeeping event cannot precede the runtime clock")
        identity = (int(visit_id), str(phase), int(due_at))
        if identity in self._scheduled_housekeeping:
            return
        self._scheduled_housekeeping.add(identity)
        self.env.process(self._housekeeping_timer(*identity))
        self.env.step()

    def _housekeeping_timer(self, visit_id: int, phase: str, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_housekeeping[int(self.env.now)].append((visit_id, phase, due_at))

    def take_due_housekeeping(self, at: int) -> tuple[tuple[int, str, int], ...]:
        due_times = [due_at for due_at in self._due_housekeeping if due_at <= at]
        events = tuple(event for due_at in due_times
                       for event in self._due_housekeeping.pop(due_at, ()))
        self._scheduled_housekeeping.difference_update(
            (visit_id, phase, due_at) for visit_id, phase, due_at in events
        )
        return events
