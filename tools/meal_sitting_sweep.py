"""Run a reproducible SimPy-only meal-capacity workload sweep.

This isolates independent preparation slots from hotel decisions, persistence,
staff breaks and the four-seat dining room. Integrated runs are required to
validate those production-path behaviors.
"""

import argparse
from datetime import datetime, timezone
import json
import hashlib
import math
from pathlib import Path
import subprocess

import simpy


COOK_COUNT = 2
ORDER_COUNT = 50
SEAT_CAPACITY = 50
WINDOW_SECONDS = 2 * 60 * 60
EATING_SECONDS = 10 * 60
SLOT_CAPACITIES = (1, 2, 3, 4, 6)
PREPARATION_DURATIONS = (10 * 60, 15 * 60, 20 * 60)


def _arrival_times(pattern):
    if pattern == "opening_burst":
        return [0] * ORDER_COUNT
    return [math.floor(index * WINDOW_SECONDS / ORDER_COUNT) for index in range(ORDER_COUNT)]


def _simulate(slot_capacity, preparation_seconds, pattern):
    env = simpy.Environment()
    kitchen_queue = simpy.Store(env)
    seats = simpy.Resource(env, capacity=SEAT_CAPACITY)
    orders = [
        {"sequence": sequence, "requested_at": arrival,
         "ready_event": env.event(), "cook_number": None, "slot_number": None,
         "seat_claimed_at": None, "preparation_started_at": None,
         "ready_at": None, "served_at": None}
        for sequence, arrival in enumerate(_arrival_times(pattern), start=1)
    ]
    assignments = []
    peak_seat_occupancy = 0

    def cook(cook_number, slot_number):
        while True:
            order = yield kitchen_queue.get()
            order["cook_number"] = cook_number
            order["slot_number"] = slot_number
            order["preparation_started_at"] = env.now
            assignments.append(order["sequence"])
            yield env.timeout(preparation_seconds)
            order["ready_at"] = env.now
            order["ready_event"].succeed()

    def diner(order):
        nonlocal peak_seat_occupancy
        yield env.timeout(order["requested_at"])
        with seats.request() as seat:
            yield seat
            order["seat_claimed_at"] = env.now
            peak_seat_occupancy = max(peak_seat_occupancy, len(seats.users))
            yield kitchen_queue.put(order)
            yield order["ready_event"]
            yield env.timeout(EATING_SECONDS)
            order["served_at"] = env.now

    for cook_number in range(1, COOK_COUNT + 1):
        for slot_number in range(1, slot_capacity + 1):
            env.process(cook(cook_number, slot_number))
    for order in orders:
        env.process(diner(order))

    env.run()
    close = WINDOW_SECONDS
    served_by_close = sum(order["served_at"] <= close for order in orders)
    ready_by_close = sum(order["ready_at"] <= close for order in orders)
    preparation_in_window = sum(
        max(0, min(order["ready_at"], close) - max(order["preparation_started_at"], 0))
        for order in orders
    )
    queue_waits = [order["preparation_started_at"] - order["requested_at"] for order in orders]
    seat_waits = [order["seat_claimed_at"] - order["requested_at"] for order in orders]
    served_tail = max(order["served_at"] for order in orders) - close
    return {
        "arrival_pattern": pattern,
        "orders_requested": len(orders),
        "orders_admitted": len(orders),
        "orders_ready_by_close": ready_by_close,
        "orders_served_by_close": served_by_close,
        "orders_not_served_by_close": len(orders) - served_by_close,
        "last_ready_at_seconds": max(order["ready_at"] for order in orders),
        "last_served_at_seconds": max(order["served_at"] for order in orders),
        "preparation_tail_seconds_after_close": max(
            0, max(order["ready_at"] for order in orders) - close),
        "service_tail_seconds_after_close": max(0, served_tail),
        "mean_order_queue_seconds": round(sum(queue_waits) / len(queue_waits), 2),
        "max_order_queue_seconds": max(queue_waits),
        "mean_seat_wait_seconds": round(sum(seat_waits) / len(seat_waits), 2),
        "max_seat_wait_seconds": max(seat_waits),
        "peak_seat_occupancy": peak_seat_occupancy,
        "seat_capacity": SEAT_CAPACITY,
        "preparation_slot_utilization_through_close": round(
            preparation_in_window / (COOK_COUNT * slot_capacity * close), 4),
        "fifo_assignment_sequence": assignments == sorted(assignments),
        "order_outcomes": [{key: value for key, value in order.items() if key != "ready_event"}
                           for order in orders],
    }


def run_sweep():
    results = []
    for preparation_seconds in PREPARATION_DURATIONS:
        for slot_capacity in SLOT_CAPACITIES:
            for pattern in ("opening_burst", "deterministic_spread"):
                results.append({
                    "cook_count": COOK_COUNT,
                    "slots_per_cook": slot_capacity,
                    "preparation_seconds": preparation_seconds,
                    "theoretical_opening_burst_preparations_by_close": min(
                        ORDER_COUNT,
                        COOK_COUNT * slot_capacity * (WINDOW_SECONDS // preparation_seconds),
                    ),
                    **_simulate(slot_capacity, preparation_seconds, pattern),
                })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True,
                        help="new JSON output path; existing files are never overwritten")
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists():
        parser.error(f"refusing to overwrite existing output: {output}")
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True,
    ).stdout.strip()
    dirty = bool(subprocess.run(
        ["git", "status", "--porcelain"], check=True, capture_output=True, text=True,
    ).stdout.strip())
    script_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    document = {
        "study": "controlled_meal_sitting_capacity_sweep",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "code_revision": revision,
        "worktree_dirty": dirty,
        "script_sha256": script_sha256,
        "engine": f"SimPy {simpy.__version__}",
        "model_scope": {
            "cook_count": COOK_COUNT, "orders": ORDER_COUNT,
            "seat_capacity": SEAT_CAPACITY,
            "window_seconds": WINDOW_SECONDS, "eating_seconds": EATING_SECONDS,
            "committed_cooks": True, "provider_calls": 0,
            "excluded": ["hotel database persistence", "decision choices", "staff breaks",
                         "interruption", "bootstrap", "hotel movement", "recovery"],
        },
        "results": run_sweep(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(document, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(json.dumps({"output": str(output), "code_revision": revision,
                      "cases": len(document["results"])}, sort_keys=True))


if __name__ == "__main__":
    main()
