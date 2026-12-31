# ADR-0034: Model independent per-order meal preparation slots

- Status: Accepted, amended by [ADR-0056](0056-meal-window-duty-and-cooking-takeover.md) and [ADR-0097](0097-v3-multi-slot-cooking.md)
- Date: 2026-12-11
- Supersedes: The batch assignment and capacity-policy mechanics in [ADR-0032](0032-assign-meal-batches-after-cook-acceptance.md) and [ADR-0033](0033-record-run-meal-batch-capacity-policy.md)
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0032](0032-assign-meal-batches-after-cook-acceptance.md)

## Context

The current meal prototype groups several requests under one cook task and completes them with one shared preparation timer. This cannot represent a cook's open capacity for separate orders, independent start and finish times, or a free slot being reused after one order completes. The user's intended model is that cook experience may change the number of orders a cook can prepare concurrently, while every order in a scenario takes the same time to cook.

The current hotel has four Cook roles, two assigned to each 12-hour shift. A separate day Head Chef is not eligible for the current kitchen-preparation task. The calm-hotel baseline produces about 45-50 meal requests across a full day, not necessarily within one sitting. Breakfast lasts three hours; lunch and dinner last two. The restaurant currently has four meal seats, each held through preparation and eating. These real seats can hide kitchen throughput, so capacity needs both an isolated test and an integrated hotel test.

Meal preparation duration is also unsettled. The current 30-minute timer was inherited from a generic staff task definition and is too long to use as the assumed meal-preparation time. The proposed evaluation will compare 10-, 15- and 20-minute per-order durations as scenario parameters. They are test values, not calibrated facts. Keep the 30-minute value only as a labeled legacy reference if useful for quantifying how much the inherited assumption affected prior results; do not present it as a candidate default.

## Options considered

- Keep one bounded batch with a shared completion timer. This is simple, but it treats independent orders as one all-or-nothing task and does not expose free slots or staggered completions.
- Give each order an independent preparation process and derive the maximum concurrent count from the cook's experience. This requires durable per-order assignment, timing and slot occupancy, but lets the engine model FIFO filling, independent completion, interruptions and recovery.
- Give every order a Jev decision. This exposes work at fine granularity but adds unnecessary calls for mechanical dispatch under an already accepted kitchen-work commitment and risks turning queue mechanics into decision spam.

## Decision

Represent kitchen work as independently timed meal preparations, one per admitted meal request. A Cook's typed slot capacity limits how many of that person's orders may be in preparation at once. After the person accepts a real demand-backed kitchen task, the engine assigns the oldest eligible pending orders to free slots in deterministic FIFO order. Each preparation receives its own start time, remaining time, completion outcome and causal links. When one completes, its request becomes ready and its slot becomes available; while the cook remains committed to the task, the engine may assign the next eligible order without another Jev call. A newly seated order also fills a free slot on an already committed cook at that boundary, in stable cook and request order, without another decision. The assignment event links directly to that order's placement event.

Pausing work preserves each unfinished preparation's own remaining time and reserved slot. Already completed orders remain ready. If a paused task is released and another Cook accepts it, transfer each unfinished preparation atomically to the new owner's free slot when resumed work starts; preserve its remaining time and clear its old slot claim. No preparation may progress under a task owned by a different Cook. Unclaimed tasks own no orders. Same-boundary claims follow the existing deterministic decision application order. Cooking skill may map to slot capacity only after fixed-capacity measurements establish useful thresholds; it does not change preparation duration, food quality, role eligibility, duty or unrelated behavior.

Evaluate fixed slot capacities of 1, 2, 3, 4 and 6 per cook and shared per-scenario preparation durations of 10, 15 and 20 minutes. Use a 50-order, two-cook controlled dinner sitting with enough seats to isolate kitchen throughput, then an integrated 80-guest/20-staff run with the real four-seat restaurant. Report orders admitted, ready and served by window close and the exact post-close tail, separating cooking time from eating and seat turnover. Do not infer 50 orders per sitting from 45-50 meal requests across a full day. Do not change production defaults or the four-seat restaurant based solely on the isolated stress test.

The architecture is accepted. Slot counts and preparation durations remain uncalibrated parameters; Stage 7a.3c measures them before any production default changes. ADR-0032's typed service-location field and cook-ownership boundary remain in force. ADR-0033's batch-capacity policy and persisted batch model are retired, while run-scoped slot capacity and preparation duration remain persisted for reproducibility.

## Consequences

- The engine can represent independent order starts, completion, FIFO slot reuse, remaining duration and causal history.
- Cook-task ownership remains an explicit person decision; per-order dispatch inside an accepted task is deterministic mechanics.
- The meal-preparation schema and recovery path become more detailed, and the run persists its selected duration and slot capacity.
- The controlled 50-order study can identify a kitchen threshold without confusing it with the real four-seat room; the integrated comparison still exposes that room's effect.
- Slot counts and preparation duration remain hypotheses until measured. The study does not calibrate human cooking skill or justify changing production behavior on its own.
