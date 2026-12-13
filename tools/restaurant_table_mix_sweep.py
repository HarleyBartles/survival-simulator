"""Deterministic dinner table-mix comparison, isolated from Django and providers.

Compares an abstract solo-capacity model with a clearly synthetic cohort-fit
arm. This is capacity evidence only, not production engine validation.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import subprocess

import simpy


INVENTORIES = {
    "current_2_4": (2, 4),
    "three_2_one_4": (2, 2, 2, 4),
    "three_2_two_4": (2, 2, 2, 4, 4),
    "four_2_one_4": (2, 2, 2, 2, 4),
    "four_2_two_4": (2, 2, 2, 2, 4, 4),
}
WINDOW = 2 * 60 * 60
TAIL = 60 * 60
EAT_SECONDS = 10 * 60
PREP_SECONDS = 15 * 60
COOK_SLOTS = 2


@dataclass
class Party:
    code: str
    size: int
    arrival: int
    table: tuple[int, ...] | None = None
    claimed_seats: int = 0
    seated_at: int | None = None
    prep_started_at: list[int] = field(default_factory=list)
    diner_served_at: list[int] = field(default_factory=list)
    served_at: int | None = None


def _arrival_trace(kind: str, cohort: bool) -> list[Party]:
    """Return fixed dinner arrivals: rush, peak/quieter/closing spread, late fit stress."""
    if kind == "opening_rush":
        arrivals = [0] * 12
    elif kind == "dinner_spread":
        # 24 arrivals with mixed party sizes across peak, quieter middle and close.
        arrivals = [0] * 8 + [900] * 4 + [2400] * 2 + [3600] * 2 + [4800] * 4 + [6000] * 4
    elif kind == "quiet_interval":
        # A bounded lower-load trace with an explicit gap between arrivals.
        arrivals = [0] * 3 + [900] * 2 + [3600] + [6000] * 2
    else:
        raise ValueError(kind)
    sizes = ([1, 2, 3, 1, 2, 1] * 6) if cohort else [1] * len(arrivals)
    parties = []
    for index, at in enumerate(arrivals):
        size = sizes[index] if cohort else 1
        parties.append(Party(f"p{index + 1:03}", size, at))
    if kind == "dinner_spread" and cohort:
        # In-window, larger than any single or joinable table configuration.
        parties.append(Party("oversize-five", 5, 6600))
    return parties


def _nearest_fit(tables: list[dict], party_size: int, *, combine_two_tops: bool) -> tuple[dict, ...] | None:
    free = [t for t in tables if t["party"] is None and t["seats"] >= party_size]
    if free:
        return (min(free, key=lambda t: (t["seats"], t["index"])),)
    if combine_two_tops and party_size <= 4:
        two_tops = sorted((t for t in tables
                           if t["party"] is None and t["seats"] == 2),
                          key=lambda t: t["index"])
        if len(two_tops) >= 2:
            return tuple(two_tops[:2])
    return None


def _compatible_table_ids(tables: list[dict], parties: list[Party], *,
                          combine_two_tops: bool) -> set[int]:
    free = [t for t in tables if t["party"] is None]
    compatible_ids = set()
    for party in parties:
        fitting_tables = [t for t in free if t["seats"] >= party.size]
        compatible_ids.update(t["index"] for t in fitting_tables)
        if fitting_tables or not combine_two_tops or not 3 <= party.size <= 4:
            continue
        two_tops = sorted((t for t in free if t["seats"] == 2),
                          key=lambda t: t["index"])
        if len(two_tops) >= 2:
            compatible_ids.update(t["index"] for t in two_tops[:2])
    return compatible_ids


def _simulate(inventory: tuple[int, ...], trace_name: str, cohort: bool,
              combine_two_tops: bool = False) -> dict:
    env = simpy.Environment()
    tables = [{"index": i, "seats": capacity, "party": None, "occupied": 0}
              for i, capacity in enumerate(inventory, 1)]
    kitchen = simpy.Resource(env, capacity=COOK_SLOTS)
    parties = _arrival_trace(trace_name, cohort)
    unseated: list[Party] = []
    admitted: list[Party] = []
    allocation_trace = []
    active_waiters: dict[str, Party] = {}
    stranded_seat_seconds = 0
    last_observation = 0

    def observe_stranding(now: int):
        nonlocal stranded_seat_seconds, last_observation
        elapsed = now - last_observation
        if elapsed > 0 and active_waiters:
            free = [t for t in tables if t["party"] is None]
            compatible_ids = _compatible_table_ids(
                free, list(active_waiters.values()),
                combine_two_tops=combine_two_tops)
            stranded = sum(t["seats"] for t in free if t["index"] not in compatible_ids)
            stranded_seat_seconds += stranded * elapsed
        last_observation = now

    waiting: list[Party] = []
    wake_dispatcher = env.event()
    closed = False

    def signal_dispatcher():
        nonlocal wake_dispatcher
        if not wake_dispatcher.triggered:
            wake_dispatcher.succeed()

    def dine(party: Party):
        yield env.timeout(party.arrival)
        if party.arrival >= WINDOW:
            unseated.append(party)
            allocation_trace.append({"party": party.code, "size": party.size,
                                     "arrival": party.arrival, "outcome": "arrived_after_close"})
            return
        observe_stranding(env.now)
        waiting.append(party)
        active_waiters[party.code] = party
        observe_stranding(env.now)
        allocation_trace.append({"party": party.code, "size": party.size,
                                 "arrival": party.arrival, "outcome": "queued"})
        signal_dispatcher()
        yield party.seated_event
        diner_served_times = []

        def serve_one_diner():
            with kitchen.request() as request:
                yield request
                party.prep_started_at.append(env.now)
                yield env.timeout(PREP_SECONDS)
            yield env.timeout(EAT_SECONDS)
            diner_served_times.append(env.now)

        diner_processes = [env.process(serve_one_diner()) for _ in range(party.size)]
        yield simpy.events.AllOf(env, diner_processes)
        party.diner_served_at = diner_served_times
        party.served_at = max(diner_served_times)
        observe_stranding(env.now)
        claimed_tables = [t for t in tables if t["index"] in party.table]
        for table in claimed_tables:
            table["occupied"] += party.served_at - party.seated_at
            table["party"] = None
        allocation_trace.append({"party": party.code, "outcome": "released",
                                 "tables": list(party.table), "released_at": env.now})
        observe_stranding(env.now)
        signal_dispatcher()

    def dispatch():
        nonlocal wake_dispatcher
        while not closed or waiting:
            if closed and waiting:
                observe_stranding(env.now)
                for party in waiting:
                    unseated.append(party)
                    allocation_trace.append({"party": party.code, "size": party.size,
                                             "arrival": party.arrival,
                                             "outcome": "tail_deadline_unseated"})
                waiting.clear()
                active_waiters.clear()
                break
            progressed = False
            for party in list(waiting):
                claimed_tables = _nearest_fit(tables, party.size,
                                              combine_two_tops=combine_two_tops)
                if claimed_tables is None:
                    continue
                observe_stranding(env.now)
                waiting.remove(party)
                active_waiters.pop(party.code, None)
                party.table = tuple(t["index"] for t in claimed_tables)
                party.claimed_seats = sum(t["seats"] for t in claimed_tables)
                party.seated_at = env.now
                for table in claimed_tables:
                    table["party"] = party.code
                admitted.append(party)
                party.seated_event.succeed()
                allocation_trace.append({"party": party.code, "size": party.size,
                                         "arrival": party.arrival,
                                         "tables": list(party.table),
                                         "table_seats": sum(t["seats"] for t in claimed_tables),
                                         "joined": len(claimed_tables) > 1,
                                         "seated_at": env.now})
                observe_stranding(env.now)
                progressed = True
                break
            if progressed:
                continue
            wake_dispatcher = env.event()
            yield wake_dispatcher

    for party in parties:
        party.seated_event = env.event()

    env.process(dispatch())
    for party in parties:
        env.process(dine(party))
    def close_window():
        nonlocal closed
        yield env.timeout(WINDOW + TAIL)
        observe_stranding(env.now)
        closed = True
        signal_dispatcher()
    env.process(close_window())
    # Run past the tail boundary so its ordinary-priority close callback runs.
    env.run(until=WINDOW + TAIL + 1)
    if waiting:
        raise RuntimeError("tail deadline failed to expire remaining unseated parties")
    # Admission and queueing close at the tail deadline; admitted diners finish.
    env.run()
    finish = max((p.served_at or 0 for p in parties), default=0)
    wait_values = [p.seated_at - p.arrival for p in admitted]
    prep_waits = [start - p.seated_at for p in admitted for start in p.prep_started_at]
    window = WINDOW
    occupied_open_table_seconds = sum(
        max(0, min(p.served_at or env.now, WINDOW) - p.seated_at) * len(p.table or ())
        for p in admitted if p.seated_at is not None
    )
    occupied_open_seat_seconds = sum(
        max(0, min(p.served_at or env.now, WINDOW) - p.seated_at) * p.size
        for p in admitted if p.seated_at is not None
    )
    occupied_table_seconds = sum(t["occupied"] for t in tables)
    seat_capacity = sum(inventory)
    return {
        "inventory": list(inventory), "total_seats": seat_capacity,
        "arm": ("synthetic_cohort_fit_with_joining" if cohort and combine_two_tops else
                "synthetic_cohort_fit_single_table" if cohort else "solo_table_capacity_model"),
        "combine_two_free_two_tops": combine_two_tops,
        "arrival_trace": trace_name,
        "trace_inputs": [{"party": p.code, "size": p.size, "arrival": p.arrival}
                         for p in parties],
        "party_count": len(parties),
        "diner_count": sum(p.size for p in parties if p.arrival < WINDOW),
        "meal_orders": sum(p.size for p in admitted),
        "admitted_parties": len(admitted),
        "parties_complete_by_close": sum(p.served_at is not None and p.served_at <= WINDOW for p in parties),
        "meal_orders_served_by_close": sum(1 for p in parties for at in p.diner_served_at if at <= WINDOW),
        "meal_orders_served_by_tail": sum(1 for p in parties for at in p.diner_served_at if at <= WINDOW + TAIL),
        "meal_orders_admitted": sum(p.size for p in admitted),
        "unseated_cohorts": len(unseated),
        "unseated_diners": sum(p.size for p in unseated),
        "completion_tail_seconds": max(0, finish - WINDOW),
        "post_tail_admitted_parties_completed": all(p.served_at is not None for p in admitted),
        "seat_wait_mean": round(sum(wait_values) / len(wait_values), 2) if wait_values else 0,
        "seat_wait_p95": sorted(wait_values)[math.ceil(.95 * len(wait_values)) - 1] if wait_values else 0,
        "seat_wait_max": max(wait_values, default=0),
        "preparation_wait_mean_per_meal": round(sum(prep_waits) / len(prep_waits), 2) if prep_waits else 0,
        "preparation_wait_p95_per_meal": sorted(prep_waits)[math.ceil(.95 * len(prep_waits)) - 1] if prep_waits else 0,
        "preparation_wait_max_per_meal": max(prep_waits, default=0),
        "table_count_utilization": round(occupied_open_table_seconds / (len(tables) * window), 4),
        "seat_weighted_utilization": round(occupied_open_seat_seconds / (seat_capacity * window), 4),
        "stranded_seat_seconds": stranded_seat_seconds,
        "table_occupied_seconds_including_tail": {f"table-{t['index']:03}": t["occupied"] for t in tables},
        "allocation_trace": allocation_trace,
    }


def run_sweep() -> dict:
    rows = []
    for name, inventory in INVENTORIES.items():
        for trace_name in ("opening_rush", "dinner_spread", "quiet_interval"):
            for cohort, combine in ((False, False), (True, False), (True, True)):
                rows.append({"case": name, **_simulate(inventory, trace_name, cohort, combine)})
    return {"study": "dinner_table_mix_controlled_sweep",
            "scope": "deterministic SimPy capacity comparison; no Django, database or provider calls",
            "allocation_policy": {
                "arrival_order": "simulation arrival-event order; equal-time parties follow trace input order",
                "queue_scan": "scan oldest to newest, skip currently infeasible parties, allocate the first feasible party, then rescan after each claim or release",
                "single_table": "smallest free fitting table by seat capacity, then lowest table index",
                "two_top_join": "when enabled, a size-3-or-4 party with no single fitting free table claims the two lowest-index free 2-tops",
                "service_window_and_tail": "arrivals at or after service close are unseated; pending parties may allocate until the tail deadline, then remaining parties are unseated while admitted meals drain",
            },
            "service_window_seconds": WINDOW, "tail_seconds": TAIL,
            "eating_seconds": EAT_SECONDS, "preparation_seconds": PREP_SECONDS,
            "cook_slots": COOK_SLOTS, "results": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error(f"refusing to overwrite existing output: {output}")
    result = run_sweep()
    result["code_revision"] = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    result["script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "cases": len(result["results"]),
                      "script_sha256": result["script_sha256"]}, indent=2))


if __name__ == "__main__":
    main()
