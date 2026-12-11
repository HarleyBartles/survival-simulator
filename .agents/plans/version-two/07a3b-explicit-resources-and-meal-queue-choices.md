# Stage 7a.3b Person-Specific Meal Seat Queue Choices

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give a diner an informed, owner-only choice to continue waiting for a meal seat or pursue another eligible activity, with patience, deterministic cancellation and recovery, while preserving the committed meal after a seat is claimed.

**Architecture:** The durable Activity record is the source of truth for a pre-order seat request, including FIFO request time and wait reason. The meal request remains absent until seat claim. SimPy reconstructs the seat queue and uses a timeout derived from the persisted owner's patience trait and one typed policy. A queue-entry event wakes only its owner. A typed wait choice retains the current request; another eligible activity interrupts it only while its wait reason is `seating`. The engine owns the mechanical timeout and cancellation; provider time does not advance the simulation.

**Stack:** Django, MySQL, Pydantic codex, SimPy 4.1.2, React, local System One with hosted Jev fallback.

**Spec:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0031](../../../docs/decisions/0031-purposeful-meal-seat-waiting.md).

**Execution Strategy:** `executing-plans`. The typed packet, SimPy ordering, durable activity transitions, provider behavior and UI projection share one frozen-choice contract and should be reviewed as one connected implementation. Obtain a fresh independent Luna review of the exact PR head.

## JIT refresh

Refreshed 11 December 2026 against v2 commit `52b7ca91b198fc0f53bfd68c5bf1e8da36e87c5c`, after PR #78. The merged engine already validates explicit resource capacity, reconstructs seat requests in durable `resource_requested_at` order, creates no MealRequest before a seat claim, commits seat and order together, and distinguishes `seating` from `meal_preparation`. The current meal activity is not decision-interruptible; `ActivityInterruptionContext` has no wait reason; a queue request has no owner-visible entry event, patience deadline or wait/leave option. Packet contract is centralized at `world.codex.CONTRACT_VERSION == 25`. There is no Django schema change needed if the deadline is deterministically derived from `resource_requested_at` and the persisted patience trait; old runs are disposable, but schema must still report current before any new local run.

## Constraints

- The engine generates feasible options; System One or Jev only chooses among the frozen options. All alternatives still require the person's pressure, setting, reachability, knowledge, access and any schedule conditions.
- Only a person whose own seat request joins a full queue receives the queue observation. A count-ahead must come from an observable queue; do not infer an expected wait from hidden queue state. Queue changes do not wake existing waiters or bystanders. Do not expose other diners' identities, private state or true kitchen backlog.
- A wait option means continue the existing purposeful meal-seeking wait, not a generic wait. If no feasible alternative exists, the engine continues mechanically and makes no provider call.
- A leave choice is an already-eligible activity; it cancels the temporary SimPy seat-resource request and records interruption atomically. No durable meal order exists until seating. The owner may decide to seek a meal again later through ordinary grounded options. Do not hardcode a new `leave restaurant` activity.
- Patience is a normalized stable trait, not a probability. The initial mapping is one typed policy mapping 0 to 300 seconds and 1 to 1,800 seconds. Treat endpoints as provisional and test sensitivity across seeds; no claim of calibration.
- Wait deadline is based on the original durable seat request time, so repeated boundaries and restarts cannot reset patience. A timeout ends the request and wakes only its owner.
- At a tie, a seat grant already triggered at that simulated time wins over timeout. Meal-window and staff-break close retain their existing precedence over seat assignment. Preserve FIFO by request time, created sequence and id.
- After seat claim/order creation, eating is committed through preparation and completion. No post-order cancellation, spoiled/partial portions, refund or inventory behavior is added.
- Packet contract version changes only in the single source `world.codex.CONTRACT_VERSION`; old local runs may be cleared with the documented command if frozen packets are incompatible. Never add a duplicate version marker.
- Bootstrap remains a seeded, no-Jev historical lead-up before 18:00; it does not create live seat-queue observations or carry a seat waiter over cutover.

## Tasks

### Task 1: Confirm actual wait-state and decision-trigger contracts

- [ ] Trace `advance_to_next_boundary`, `freeze_decisions`, `_apply_boundary`, SimPy request reconstruction and current API person projection from merged code. Record the exact trigger path for a resource-queue join and timeout, including same-time ordering. Do not change behavior until the end-to-end path is understood.
- [ ] Confirm the old-run and local-schema procedure; check migrations and `/api/health/` before creating any disposable run. No migration is expected.

### Task 2: Define the typed wait and patience contract

- [ ] Add typed `MealSeatWaitPolicy`, `MealSeatWaitOption` and an owner-only active-wait context containing wait reason, queue count ahead, request time and deadline. Add the option to decision packet union and validation. Increment the one canonical packet contract version.
- [ ] Add `interruptible_wait_reasons` to the shared activity definition and declare eating interruptible only for `seating`; preparation and eating remain non-interruptible. Centralize the helper so rule eligibility, packet validation, task-review filters and interrupt application agree.
- [ ] Add tests for normalized patience endpoints, duration bounds, no deadline reset after restart, invalid wait option owner/activity/status, and prohibition on interrupting `meal_preparation`.

### Task 3: Emit a queue-entry boundary for the owner

- [ ] When a seat request is not immediately granted, append a causal queue-entry event with actor, activity, location, request time and queue count, without other diner details. Stop the engine at this same-time event so the owner can be frozen before later seat release or timeout.
- [ ] In the boundary service, add only that owner to affected/open-activity candidates. Build count-ahead from durable same-location seating requests ordered by `(resource_requested_at, created_sequence, id)`; keep the count in the owner's frozen packet and person inspection only.
- [ ] Prove one owner receives one request at queue entry, another waiter and a bystander receive none, and a queue event cannot expose identities or private state in API or provider criteria.

### Task 4: Make waiting and leaving meaningful choices

- [ ] Include a typed `continue_waiting` option alongside currently feasible pressure-backed activities. Preserve all existing activity eligibility rules and use the normal frozen interruption context on alternatives.
- [ ] Selecting `continue_waiting` leaves the activity/request/order state unchanged and records a causal decision outcome. Selecting an alternative cancels the seat request by interrupting only the `seating` wait, records the interruption, creates the alternative activity and causes no order or batch demand.
- [ ] When `continue_waiting` is the only feasible choice, continue mechanically without creating a Jev/System One request. Extend provider instructions and scripted test provider only as needed for the new typed option.
- [ ] Mutation-test the path that incorrectly permits interruption during preparation/eating, and the path that creates meal demand before seating.

### Task 5: Enforce patience timeout and same-time ordering

- [ ] Rebuild a timeout for each active unseated seat request from the persisted request time and owner's patience. Use SimPy events without persisting SimPy objects; cancel a timed-out request and emit a causal owner-specific timeout event that triggers reconsideration.
- [ ] Define and test ties: a triggered seat request wins over a same-time patience timeout; close phase wins over a same-time grant; stable FIFO resolves simultaneous eligible arrivals. Test both guest service close and staff-break close.
- [ ] Verify interrupted requests cannot be re-enqueued after reconstruction and stale/retried choices cannot double-cancel, duplicate events or create an order.

### Task 6: Expose truthful owner inspection

- [ ] Add person-panel fields for their own current seat wait, count ahead, patience deadline/remaining time, later preparation wait and causal queue events. Keep run-level service counters aggregate only.
- [ ] Do not present predictions as observed state. The UI distinguishes `waiting for a seat` from `waiting for food preparation`; it shows no queue identities and does not update a decision packet from later mutable state.
- [ ] Add API tests proving one person's queue context is absent from every other person's detail and packet.

### Task 7: Validate recovery, replay and variation

- [ ] Add falsifiable engine/service/API tests for wait choice, alternative cancellation, patience expiry, seat release, simultaneous request ordering, close/tie semantics, persisted-answer recovery, and recorded-choice replay without provider calls. Mutation-prove tests for queue cancellation, FIFO, owner-only wake and close/timeout ordering.
- [ ] Run scripted 100-person service scenarios for three fixed seeds across breakfast/lunch/dinner and staff breaks. Record seat waits separately from preparation waits, patience/hunger distributions, wait/leave rates, repeated eat attempts, service throughput, decisions/provider calls, boundary time, packet and event bytes, and representative traces. Repeat sensitivity at patience policy bounds.
- [ ] Run one bounded real local-System-One scenario long enough to observe queue decisions if throughput allows. Keep local provider and hosted fallback counts explicit; this does not calibrate behavior.
- [ ] Inspect replayed packets, event payloads, state and API traces for equivalence; clearly report any limitation. Run focused backend suite, migration drift, Django checks, frontend lint/build and `git diff --check`.

### Task 8: Close and publish

- [ ] Update ADR/design/roadmap/feature map with evidence and limitations. Keep checkboxes accurate and inspect the live dashboard.
- [ ] Request fresh exact-head independent review; resolve findings, rerun affected checks, and merge into `codex/version-2-simpy` only after green review and checks. Fast-forward the destination checkout, verify clean tree and current schema, and confirm dashboard-derived plan status.

## Exit condition

The slice closes when only the queue owner gets a frozen, identity-free seat observation; purposeful waiting and feasible alternatives have mechanically correct effects; patience expiry, ties, close, cancellation and FIFO are deterministic and recoverable; order creation remains atomic with seating; no call is made for a singleton wait; three seeded service traces show no requeue/decision loop; person inspection explains seat versus preparation waits; and a bounded real local-provider run records provider/fallback outcomes or states why no queue choice occurred.

## Research

- [SimPy shared resources](https://simpy.readthedocs.io/en/stable/topical_guides/resources.html) documents FIFO resource queues and request cancellation.
- [SimPy resource API](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html) documents request and resource event semantics.
- [SimPy Bank Renege example](https://simpy.readthedocs.io/en/4.1.0/examples/bank_renege.html) demonstrates a finite patience timeout racing a resource request. This plan must still define game-specific close precedence and owner-only observations.
