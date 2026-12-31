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
    decision_state_version: int = 0


class RunRuntime:
    """One environment retained by one fenced Run owner."""

    def __init__(self, identity: RunIdentity, simulation_time: int):
        self.identity = identity
        self.env = simpy.Environment(initial_time=simulation_time)
        self.invalidated = False
        self._due_orders: dict[int, list[int]] = defaultdict(list)
        self._scheduled_orders: dict[int, int] = {}
        self.restaurant_slot_resources: dict[int, simpy.Resource] = {}
        self._restaurant_slot_requests: dict[int, tuple[int, simpy.Resource, object]] = {}
        self._due_meal_service_waits: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self._scheduled_meal_service_waits: dict[int, int] = {}
        self._due_housekeeping: dict[int, list[tuple[int, str, int]]] = defaultdict(list)
        self._scheduled_housekeeping: set[tuple[int, str, int]] = set()
        self._due_person_hunger: dict[int, list[int]] = defaultdict(list)
        self._scheduled_person_hunger: dict[int, int] = {}
        self._due_person_fatigue: dict[int, list[int]] = defaultdict(list)
        self._scheduled_person_fatigue: dict[int, int] = {}
        self._due_person_thirst: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self._scheduled_person_thirst: dict[int, int] = {}
        self._due_person_recreation: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self._scheduled_person_recreation: dict[int, int] = {}
        self._due_water_journeys: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self._scheduled_water_journeys: dict[int, int] = {}
        self._due_sleep: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self._scheduled_sleep: dict[int, int] = {}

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
        order_id, due_at = int(order_id), int(due_at)
        if self._scheduled_orders.get(order_id) == due_at:
            return
        self._scheduled_orders[order_id] = due_at
        self.env.process(self._order_timer(order_id, due_at))
        # Run SimPy's Initialize event now so its timeout is queued before a
        # later advance_to() queues the boundary stop event at the same time.
        self.env.step()

    def _order_timer(self, order_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_orders[int(self.env.now)].append(order_id)

    def replace_order_timers(self, timers: dict[int, int]) -> None:
        """Reconcile travel, waiting and preparation timers from committed SQL."""
        timers = {int(order_id): int(due_at) for order_id, due_at in timers.items()}
        old = self._scheduled_orders.copy()
        self._scheduled_orders = {}
        for order_id, due_at in sorted(timers.items()):
            if old.get(order_id) == due_at:
                self._scheduled_orders[order_id] = due_at
            else:
                self.schedule_order(order_id, due_at)

    def replace_restaurant_slots(self, cooks: tuple[int, ...], capacity: int,
                                 assignments: tuple[tuple[int, int], ...]) -> None:
        """Reconcile per-cook slot requests from committed preparing orders."""
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if capacity < 1:
            raise ValueError("restaurant slot capacity must be positive")
        desired = {int(order_id): int(cook_id) for order_id, cook_id in assignments}
        if len(desired) != len(assignments):
            raise ValueError("a preparing order cannot occupy more than one cook slot")
        counts: dict[int, int] = defaultdict(int)
        for cook_id in desired.values():
            counts[cook_id] += 1
        if any(count > capacity for count in counts.values()):
            raise ValueError("durable preparations exceed the saved cook slot capacity")
        cook_ids = {int(cook_id) for cook_id in cooks} | set(counts)
        for cook_id in sorted(cook_ids):
            resource = self.restaurant_slot_resources.get(cook_id)
            if resource is None:
                self.restaurant_slot_resources[cook_id] = simpy.Resource(
                    self.env, capacity=capacity,
                )
            elif resource.capacity != capacity:
                raise ValueError("a Run's saved cook slot capacity cannot change in a live runtime")
        for order_id, (cook_id, resource, request) in tuple(
                self._restaurant_slot_requests.items()):
            if desired.get(order_id) != cook_id:
                resource.release(request)
                self._restaurant_slot_requests.pop(order_id, None)
        for order_id, cook_id in assignments:
            order_id, cook_id = int(order_id), int(cook_id)
            if order_id in self._restaurant_slot_requests:
                continue
            resource = self.restaurant_slot_resources[cook_id]
            request = resource.request()
            if not request.triggered:
                request.cancel()
                raise ValueError("durable preparation could not acquire its cook slot")
            self._restaurant_slot_requests[order_id] = (cook_id, resource, request)

    def take_due_orders(self, at: int) -> tuple[int, ...]:
        """Return each timer occurrence once after advancing to its boundary."""
        ready = []
        for due_at in [value for value in self._due_orders if value <= at]:
            for order_id in self._due_orders.pop(due_at, ()):
                if self._scheduled_orders.get(order_id) == due_at:
                    self._scheduled_orders.pop(order_id, None)
                    ready.append(order_id)
        return tuple(ready)

    def replace_meal_service_wait_timers(self, timers: dict[int, int]) -> None:
        timers = {int(wait_id): int(due_at) for wait_id, due_at in timers.items()}
        old = self._scheduled_meal_service_waits.copy()
        self._scheduled_meal_service_waits = {}
        for wait_id, due_at in sorted(timers.items()):
            if old.get(wait_id) == due_at:
                self._scheduled_meal_service_waits[wait_id] = due_at
                continue
            if due_at < self.env.now:
                raise ValueError("meal service wait deadline cannot precede the runtime clock")
            self._scheduled_meal_service_waits[wait_id] = due_at
            self.env.process(self._meal_service_wait_timer(wait_id, due_at))
            self.env.step()

    def _meal_service_wait_timer(self, wait_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_meal_service_waits[int(self.env.now)].append((wait_id, due_at))

    @property
    def next_meal_service_wait_due_at(self) -> int | None:
        return min(self._scheduled_meal_service_waits.values(), default=None)

    def take_due_meal_service_waits(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_meal_service_waits if due_at <= at]
        events = tuple(event for due_at in due_times
                       for event in self._due_meal_service_waits.pop(due_at, ()))
        ready = []
        for wait_id, due_at in events:
            if self._scheduled_meal_service_waits.get(wait_id) == due_at:
                self._scheduled_meal_service_waits.pop(wait_id, None)
                ready.append(wait_id)
        return tuple(ready)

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

    def schedule_person_hunger(self, person_id: int, due_at: int) -> None:
        """Schedule an individual tolerance crossing or deferred review."""
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        if due_at < self.env.now:
            raise ValueError("person pressure boundary cannot precede the runtime clock")
        person_id, due_at = int(person_id), int(due_at)
        if self._scheduled_person_hunger.get(person_id) == due_at:
            return
        self._scheduled_person_hunger[person_id] = due_at
        self.env.process(self._person_hunger_timer(person_id, due_at))
        self.env.step()

    def replace_person_hunger_timers(self, timers: dict[int, int]) -> None:
        """Replace derived pressure deadlines after a durable state commit."""
        timers = {int(person_id): int(due_at) for person_id, due_at in timers.items()}
        old = self._scheduled_person_hunger.copy()
        self._scheduled_person_hunger = {}
        for person_id, due_at in sorted(timers.items()):
            if old.get(person_id) == due_at:
                self._scheduled_person_hunger[person_id] = due_at
            else:
                self.schedule_person_hunger(person_id, due_at)

    def _person_hunger_timer(self, person_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_person_hunger[int(self.env.now)].append(person_id)

    @property
    def next_person_hunger_due_at(self) -> int | None:
        return min(self._scheduled_person_hunger.values(), default=None)

    def take_due_person_hunger(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_person_hunger if due_at <= at]
        events = tuple((person_id, due_at) for due_at in due_times
                       for person_id in self._due_person_hunger.pop(due_at, ()))
        ready = []
        for person_id, due_at in events:
            if self._scheduled_person_hunger.get(person_id) == due_at:
                self._scheduled_person_hunger.pop(person_id, None)
                ready.append(person_id)
        return tuple(ready)

    def replace_person_fatigue_timers(self, timers: dict[int, int]) -> None:
        """Replace derived individual fatigue crossings after committed state changes."""
        timers = {int(person_id): int(due_at) for person_id, due_at in timers.items()}
        old = self._scheduled_person_fatigue.copy()
        self._scheduled_person_fatigue = {}
        for person_id, due_at in sorted(timers.items()):
            if old.get(person_id) == due_at:
                self._scheduled_person_fatigue[person_id] = due_at
                continue
            if due_at < self.env.now:
                raise ValueError("person fatigue boundary cannot precede the runtime clock")
            self._scheduled_person_fatigue[person_id] = due_at
            self.env.process(self._person_fatigue_timer(person_id, due_at))
            self.env.step()

    def schedule_person_fatigue(self, person_id: int, due_at: int) -> None:
        timers = self._scheduled_person_fatigue.copy()
        timers[int(person_id)] = int(due_at)
        self.replace_person_fatigue_timers(timers)

    def _person_fatigue_timer(self, person_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_person_fatigue[int(self.env.now)].append((person_id, due_at))

    @property
    def next_person_fatigue_due_at(self) -> int | None:
        return min(self._scheduled_person_fatigue.values(), default=None)

    def take_due_person_fatigue(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_person_fatigue if due_at <= at]
        events = tuple((person_id, due_at) for due_at in due_times
                       for person_id, due_at in self._due_person_fatigue.pop(due_at, ()))
        ready = []
        for person_id, due_at in events:
            if self._scheduled_person_fatigue.get(person_id) == due_at:
                self._scheduled_person_fatigue.pop(person_id, None)
                ready.append(person_id)
        return tuple(ready)

    def replace_person_thirst_timers(self, timers: dict[int, int]) -> None:
        timers = {int(person_id): int(due_at) for person_id, due_at in timers.items()}
        old = self._scheduled_person_thirst.copy()
        self._scheduled_person_thirst = {}
        for person_id, due_at in sorted(timers.items()):
            if old.get(person_id) == due_at:
                self._scheduled_person_thirst[person_id] = due_at
                continue
            if due_at < self.env.now:
                raise ValueError("person thirst boundary cannot precede the runtime clock")
            self._scheduled_person_thirst[person_id] = due_at
            self.env.process(self._person_thirst_timer(person_id, due_at))
            self.env.step()

    def schedule_person_thirst(self, person_id: int, due_at: int) -> None:
        timers = self._scheduled_person_thirst.copy()
        timers[int(person_id)] = int(due_at)
        self.replace_person_thirst_timers(timers)

    def _person_thirst_timer(self, person_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_person_thirst[int(self.env.now)].append((person_id, due_at))

    @property
    def next_person_thirst_due_at(self) -> int | None:
        return min(self._scheduled_person_thirst.values(), default=None)

    def take_due_person_thirst(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_person_thirst if due_at <= at]
        events = tuple((person_id, due_at) for due_at in due_times
                       for person_id, due_at in self._due_person_thirst.pop(due_at, ()))
        ready = []
        for person_id, due_at in events:
            if self._scheduled_person_thirst.get(person_id) == due_at:
                self._scheduled_person_thirst.pop(person_id, None)
                ready.append(person_id)
        return tuple(ready)

    def replace_person_recreation_timers(self, timers: dict[int, int]) -> None:
        timers = {int(person_id): int(due_at) for person_id, due_at in timers.items()}
        old = self._scheduled_person_recreation.copy()
        self._scheduled_person_recreation = {}
        for person_id, due_at in sorted(timers.items()):
            if old.get(person_id) == due_at:
                self._scheduled_person_recreation[person_id] = due_at
                continue
            self.schedule_person_recreation(person_id, due_at)

    def schedule_person_recreation(self, person_id: int, due_at: int) -> None:
        if self.invalidated:
            raise RuntimeError("v3 Run runtime is invalidated")
        person_id, due_at = int(person_id), int(due_at)
        if due_at < self.env.now:
            raise ValueError("person recreation boundary cannot precede the runtime clock")
        if self._scheduled_person_recreation.get(person_id) == due_at:
            return
        self._scheduled_person_recreation[person_id] = due_at
        self.env.process(self._person_recreation_timer(person_id, due_at))
        self.env.step()

    def _person_recreation_timer(self, person_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_person_recreation[int(self.env.now)].append((person_id, due_at))

    @property
    def next_person_recreation_due_at(self) -> int | None:
        return min(self._scheduled_person_recreation.values(), default=None)

    def take_due_person_recreation(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_person_recreation if due_at <= at]
        events = tuple((person_id, due_at) for due_at in due_times
                       for person_id, due_at in self._due_person_recreation.pop(due_at, ()))
        ready = []
        for person_id, due_at in events:
            if self._scheduled_person_recreation.get(person_id) == due_at:
                self._scheduled_person_recreation.pop(person_id, None)
                ready.append(person_id)
        return tuple(ready)

    def replace_water_journey_timers(self, timers: dict[int, int]) -> None:
        timers = {int(journey_id): int(due_at) for journey_id, due_at in timers.items()}
        old = self._scheduled_water_journeys.copy()
        self._scheduled_water_journeys = {}
        for journey_id, due_at in sorted(timers.items()):
            if old.get(journey_id) == due_at:
                self._scheduled_water_journeys[journey_id] = due_at
                continue
            if due_at < self.env.now:
                raise ValueError("water journey boundary cannot precede the runtime clock")
            self._scheduled_water_journeys[journey_id] = due_at
            self.env.process(self._water_journey_timer(journey_id, due_at))
            self.env.step()

    def _water_journey_timer(self, journey_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_water_journeys[int(self.env.now)].append((journey_id, due_at))

    @property
    def next_water_journey_due_at(self) -> int | None:
        return min(self._scheduled_water_journeys.values(), default=None)

    def take_due_water_journeys(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_water_journeys if due_at <= at]
        events = tuple((journey_id, due_at) for due_at in due_times
                       for journey_id, due_at in self._due_water_journeys.pop(due_at, ()))
        ready = []
        for journey_id, due_at in events:
            if self._scheduled_water_journeys.get(journey_id) == due_at:
                self._scheduled_water_journeys.pop(journey_id, None)
                ready.append(journey_id)
        return tuple(ready)

    def replace_sleep_timers(self, timers: dict[int, int]) -> None:
        timers = {int(episode_id): int(due_at) for episode_id, due_at in timers.items()}
        old = self._scheduled_sleep.copy()
        self._scheduled_sleep = {}
        for episode_id, due_at in sorted(timers.items()):
            if old.get(episode_id) == due_at:
                self._scheduled_sleep[episode_id] = due_at
                continue
            if due_at < self.env.now:
                raise ValueError("sleep boundary cannot precede the runtime clock")
            self._scheduled_sleep[episode_id] = due_at
            self.env.process(self._sleep_timer(episode_id, due_at))
            self.env.step()

    def _sleep_timer(self, episode_id: int, due_at: int):
        yield self.env.timeout(due_at - self.env.now)
        self._due_sleep[int(self.env.now)].append((episode_id, due_at))

    @property
    def next_sleep_due_at(self) -> int | None:
        return min(self._scheduled_sleep.values(), default=None)

    def take_due_sleep(self, at: int) -> tuple[int, ...]:
        due_times = [due_at for due_at in self._due_sleep if due_at <= at]
        events = tuple((episode_id, due_at) for due_at in due_times
                       for episode_id, due_at in self._due_sleep.pop(due_at, ()))
        ready = []
        for episode_id, due_at in events:
            if self._scheduled_sleep.get(episode_id) == due_at:
                self._scheduled_sleep.pop(episode_id, None)
                ready.append(episode_id)
        return tuple(ready)
