# SimPy Shared Resource Mapping Sequence

## Purpose

Add scarce-resource behavior to the hotel simulation in bounded, reviewable slices. Use SimPy primitives only where their scheduling or contention behavior clarifies a real hotel interaction. Do not replace durable domain state with transient runtime state or use a generic primitive merely because it is available.

This is a forward sequence, not an implementation JIT. Refresh a slice against the current main, accepted ADRs, RunRuntime implementation, and relevant domain code before assigning it. Each slice gets its own JIT and acceptance review. Numerical defaults remain hypotheses until the Stage 6 capacity and service studies provide evidence.

## Shared contract

- MySQL remains the durable authority for Run inputs, inventory, claims, requests, tasks, outcomes, and causal events. SimPy resources are per-Run runtime objects reconstructed from that persisted state.
- A committed state transition and its event history remain atomic at the existing Run boundary. A rebuild must reproduce effective capacity, current users, waiting requests, and remaining work without repeating a completed effect.
- D1 owns people’s choices. SimPy determines mechanical availability, contention, timing, and outcomes after an eligible choice; it does not choose or force work for a person.
- Each Sandbox setting has a named meaning, unit, validation, and default. Effective values are persisted on Run creation, can be overridden during setup, and are immutable after the Run starts. Default changes affect future Runs only.
- Keep staff identity and schedule visible. Represent each staff member’s available work slots explicitly; a pooled role count must not hide who is working, that person’s schedule, or task ownership.
- Preserve stable ordering and replay at simultaneous boundaries. A resource request is not a durable claim until the SQL transition commits.

## Bounded sequence

Prerequisite: integrate and stabilize the approved long-lived Run-owned SimPy Runtime, including reconstruction from SQL and deterministic parity with the synchronous boundary path. Resource work must build on the accepted runtime contract rather than introducing a second runtime owner.

| Order | Slice | Primitive candidate | Scope and exit |
| --- | --- | --- | --- |
| 1 | Cook work slots | Per-person `Resource` capacity | Reconcile the existing per-order meal-preparation slots ([ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md)) with staff identity, on-shift availability, and the RunRuntime. Preserve D1 acceptance of real cook work and deterministic assignment of eligible meal orders. A preparation already started completes after shift end. Preserve current slot semantics; numeric values remain uncalibrated and no default is selected from a constructed test. |
| 2 | Raw-food stock | Discrete `Container` | Add one homogeneous raw-food unit type and a first-class per-Run starting-stock Sandbox setting with a default ([ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md)). At the preparation-start boundary, acquire an eligible cook slot and consume exactly one unit atomically; a queued order or slot wait consumes nothing, and zero stock must not leave a cook slot held. One completed preparation produces one meal portion. Once started, the unit is spent even if preparation is interrupted or spoiled. No replenishment or ingredients in this slice. At zero stock, no new preparation starts; preserve pending demand and existing person choices/outcomes. Amend the meal-service boundary before implementation because [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md) currently excludes general inventory and spoilage. |
| 3 | Restaurant tables | Evaluate `Store`/`FilterStore` against the current allocator | Keep each table as a durable object with identity and seat capacity ([ADR-0041](../../docs/decisions/0041-party-table-joining.md)). Compare a filtered Store checkout/release model with `RestaurantTableAllocator` using solo seating, smallest-fitting selection, party cutoffs, deterministic grouping, atomic two-two-top joining, durable claims, release, and rebuild/replay. Adopt a Store only if it preserves those behaviors with less complexity; otherwise retain the allocator. This slice is an evaluation, not a commitment to Store. |
| 4 | Housekeeping work slots | Per-person `Resource` capacity | After the Stage 6 daily cleaning demand mechanic exists, give each on-duty housekeeper one simultaneous room-cleaning slot. Keep room tasks and access/consent state in SQL ([ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md)). Do not start cleaning off shift or in occupied rooms. Cleaning already underway may finish after shift end. Use the named Sandbox cleaning-duration setting and preserve overdue-task priority. |
| 5 | Reception service slots | Per-person `Resource` capacity | After the reception service lifecycle is implemented and its ADR accepted, represent each eligible on-duty receptionist as one active service slot ([ADR-0037](../../docs/decisions/0037-capacity-limited-reception-service.md)). Preserve the durable FIFO queue, separate queue capacity from service capacity, owner-scoped waiting observations, personal patience, and voluntary wait/leave choices. Do not let SimPy grant the answer or make a person wait without their choice. |
| 6 | Zombie corridor congestion | Evaluate a capacity-limited `Resource` or a spatial occupancy model | Defer until zombie pursuit and corridor movement are a real feature. Test a narrow corridor as a physical bottleneck (for example, a corridor that safely passes three people abreast) and compare whether the chosen primitive captures simultaneous flow, blocking, and escape behavior. This is not hotel-wide room occupancy and does not authorize grid movement by itself. |
| 7 | Water after supply interruption | Discrete `Container` | Defer until a water-off event is designed and implemented after the zombie work. Then model finite water stock with a per-Run setting/default and the existing known-source, reachable, voluntary drink flow. Do not make ordinary pre-outbreak water scarce or add rationing, contamination, or replenishment without a separate design. |

The ordering of slices 1-5 may be adjusted at assignment time if a different current-main dependency or an independent feature opportunity makes that safer. Slices 6 and 7 retain their event/feature triggers. Waiter delivery, room-service/porter delivery, ingredients, restocking, and other service roles remain separate future work after their demand-backed paths exist.

## Store decision rule

Use a Store only for a concrete collection of distinct objects whose identity and take/return lifecycle matter to the simulated process. A filtered Store may be evaluated for tables because their capacities differ. Do not mirror durable SQL task/request queues in a Store merely to call it a queue; D1 receives eligible choices and SQL remains authoritative. For every Store candidate, compare the real persisted lifecycle, atomic group operations, stable ordering, and rebuild semantics with the current implementation. Prefer the current domain allocator if the Store would only wrap it or move policy into callbacks.

## Per-slice acceptance

Each JIT must identify the source rows and events that reconstruct the resource; prove the selected path is reachable; cover full, empty, interrupted, released, and exact-time boundary behavior that applies to that primitive; and verify deterministic replay/rebuild without duplicate claims or effects. It must also show the D1 option/choice path is unchanged except for truthful feasibility and resulting outcomes. Defaults require evidence from representative runs and remain explicit hypotheses until reviewed; no single-run result is calibration.

## Current disposition

The RunRuntime prerequisite is being implemented under its own Stage 7 goal and PR path. The existing meal preparation, table allocator, housekeeping task lifecycle, and reception ADR are precedents to preserve or explicitly amend, not assumptions that a SimPy wrapper is automatically better. This sequence adds no implementation authorization and selects no numeric defaults.
