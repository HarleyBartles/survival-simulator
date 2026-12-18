"""Deterministic, engine-owned allocation of restaurant tables."""

from collections import defaultdict

import simpy

from world.codex import MEAL_SERVICE_WINDOWS, MealWindowName
from world.scenario_contract import SECONDS_PER_DAY


def meal_occurrence_opening_at(activity, meal_windows=None):
    """Return the opening time for this activity's service occurrence."""
    try:
        window_name = MealWindowName(activity["service_window_code"])
    except (KeyError, ValueError):
        return None
    windows = MEAL_SERVICE_WINDOWS if meal_windows is None else meal_windows
    window = windows.get(window_name, windows.get(window_name.value))
    if window is None:
        return None
    opening = getattr(window, "start_seconds", window.get("start_seconds")
                       if isinstance(window, dict) else None)
    closing = getattr(window, "end_seconds", window.get("end_seconds")
                      if isinstance(window, dict) else None)
    started_at = activity.get("started_at")
    if started_at is None:
        started_at = activity.get("resource_requested_at", 0)
    day_start = started_at - started_at % SECONDS_PER_DAY
    closing_at = day_start + closing
    if closing_at <= started_at:
        day_start += SECONDS_PER_DAY
    return day_start + opening


class RestaurantTableAllocator:
    """Allocate complete solo or frozen-party requests from fixed table inventory."""

    def __init__(self, env, tables, claimed_table_codes, cohorts, events):
        self.env = env
        self.tables = {item["code"]: item for item in tables}
        claim_rows = list(claimed_table_codes)
        if claim_rows and isinstance(claim_rows[0], dict):
            claimed_codes = {item["table_code"] for item in claim_rows}
            self.allocated = defaultdict(set)
            for item in claim_rows:
                self.allocated[item["cohort_code"]].add(item["table_code"])
        else:
            claimed_codes = set(claim_rows)
            self.allocated = defaultdict(set)
        self.available = [item for item in sorted(tables, key=lambda row: (row["seat_capacity"], row["code"]))
                          if item["code"] not in claimed_codes]
        self.cohorts = {item["plan_code"]: dict(item) for item in cohorts}
        self.events = events
        self.queue = []
        self.changed = env.event()
        self._scheduled_cutoffs = set()
        env.process(self._dispatch_loop())

    def request(self, activity):
        event = self.env.event()
        arrival = activity.get("resource_requested_at")
        plan = self._plan_for(activity)
        plan_code = None
        if plan is not None:
            plan_code = plan["plan_code"]
            cutoff = plan.get("cutoff_at")
            if cutoff is None:
                cutoff = plan["opening_at"] + 300 if arrival <= plan["opening_at"] else arrival + 300
                plan["cutoff_at"] = cutoff
                self.events.append({
                    "kind": "party_meal_cohort_cutoff_set", "time": self.env.now,
                    "plan_code": plan_code, "cutoff_at": cutoff,
                    "service_window": plan["service_window"],
                    "source_activity_id": str(activity["id"]),
                    "source_person_id": activity["person_id"],
                    "arrival_at": arrival,
                })
            if cutoff > self.env.now and cutoff not in self._scheduled_cutoffs:
                self._scheduled_cutoffs.add(cutoff)
                self.env.process(self._wake_at(cutoff))
        item = {"activity": activity, "event": event, "arrival": arrival if arrival is not None else self.env.now,
                "plan_code": plan_code, "close_at": activity.get("_restaurant_service_close_at")}
        self.queue.append(item)
        self._signal()
        return event

    def cancel(self, event):
        self.queue[:] = [item for item in self.queue if item["event"] is not event]
        self._signal()

    def patience_timeout(self, delay):
        event = self.env.event()
        event._ok = True
        event._value = None
        self.env.schedule(event, priority=simpy.events.NORMAL + 2, delay=delay)
        return event

    def release(self, cohort_code, table_codes):
        for code in sorted(set(table_codes)):
            table = self.tables.get(code)
            if table is not None and code not in {item["code"] for item in self.available}:
                self.available.append(table)
                self.allocated[cohort_code].discard(code)
        self.available.sort(key=lambda row: (row["seat_capacity"], row["code"]))
        self._signal()

    def _plan_for(self, activity):
        person_id = activity["person_id"]
        window = activity.get("service_window_code")
        occurrence_opening = activity.get("meal_occurrence_opening_at")
        return next((plan for plan in self.cohorts.values()
                     if plan["service_window"] == window and person_id in plan["member_ids"]
                     and (occurrence_opening is None or plan["opening_at"] == occurrence_opening)), None)

    def _signal(self):
        if not self.changed.triggered:
            self.changed.succeed()

    def _wake_at(self, due_at):
        yield self.env.timeout(max(0, due_at - self.env.now))
        self._signal()

    def _dispatch_loop(self):
        while True:
            changed = self.changed
            yield changed
            self.changed = self.env.event()
            # Let every normal-priority consequence at this logical time (including
            # arrivals exactly at cutoff) enqueue before committing scarce tables.
            batch = self.env.event()
            batch._ok = True
            batch._value = None
            self.env.schedule(batch, priority=simpy.events.NORMAL + 1, delay=0)
            yield batch
            self._dispatch()

    def _dispatch(self):
        units = self._eligible_units()
        for unit in units:
            members = unit["members"]
            size = len(members)
            tables = self._choose_tables(size)
            if not tables:
                continue
            cohort_code = unit["cohort_code"]
            assignment = {}
            for index, member in enumerate(sorted(members, key=lambda item: item["activity"]["person_id"])):
                table = tables[min(index // 2, len(tables) - 1)] if len(tables) > 1 else tables[0]
                assignment[member["activity"]["person_id"]] = table["code"]
            self.available[:] = [item for item in self.available if item["code"] not in {t["code"] for t in tables}]
            self.allocated[cohort_code].update(item["code"] for item in tables)
            for member in members:
                if not member["event"].triggered:
                    member["event"].succeed({"table": self.tables[assignment[member["activity"]["person_id"]]],
                                             "cohort_code": cohort_code})
            allocated_events = {item["event"] for item in members}
            self.queue[:] = [item for item in self.queue if item["event"] not in allocated_events]
            self.events.append({
                "kind": "restaurant_table_allocation_committed", "time": self.env.now,
                "cohort_code": cohort_code,
                "activity_ids": sorted(str(item["activity"]["id"]) for item in members),
                "member_table_codes": assignment,
                "table_codes": sorted(item["code"] for item in tables),
                "location_id": "restaurant",
            })

    def _eligible_units(self):
        grouped = defaultdict(list)
        solos = []
        units = []
        for item in self.queue:
            if item.get("close_at") is not None and self.env.now >= item["close_at"]:
                continue
            plan = self.cohorts.get(item["plan_code"])
            if plan is None:
                solos.append(item)
                continue
            cutoff = plan.get("cutoff_at")
            if cutoff is not None and item["arrival"] <= cutoff and self.env.now < cutoff:
                continue
            if cutoff is not None and item["arrival"] <= cutoff:
                grouped[item["plan_code"]].append(item)
            else:
                solos.append(item)
        for code, members in grouped.items():
            if len(members) == 1:
                item = members[0]
                solos.append(item)
                continue
            units.append({"members": members, "cohort_code": f"party-plan-{code}",
                          "arrival": min(item["arrival"] for item in members), "stable": code})
        units.extend({"members": [item], "cohort_code": f"solo-{item['activity']['id']}",
                      "arrival": item["arrival"], "stable": item["activity"]["person_id"]}
                     for item in solos)
        units.sort(key=lambda unit: (unit["arrival"], unit["stable"]))
        return units

    def _choose_tables(self, size):
        fitting = [item for item in self.available if item["seat_capacity"] >= size]
        if fitting:
            return [min(fitting, key=lambda row: (row["seat_capacity"], row["code"]))]
        if 3 <= size <= 4:
            twotops = sorted((item for item in self.available if item["seat_capacity"] == 2),
                             key=lambda row: row["code"])
            if len(twotops) >= 2:
                return twotops[:2]
        return []
