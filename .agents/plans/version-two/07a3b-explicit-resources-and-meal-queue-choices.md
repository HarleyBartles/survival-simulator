# Stage 7a.3b Person-Specific Meal Seat Queue Choices

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give a diner an informed, owner-only choice to continue waiting for a meal seat or pursue another eligible activity, with patience, deterministic cancellation and recovery, while preserving the committed meal after a seat is claimed.

**Architecture:** The durable Activity record is the source of truth for a pre-order seat request, including FIFO request time and wait reason. The meal request remains absent until seat claim. SimPy reconstructs the seat queue and uses a timeout derived from the persisted owner's patience trait and one typed policy. A queue-entry event wakes only its owner. A typed wait choice retains the current request; another eligible activity interrupts it only while its wait reason is `seating`. The engine owns the mechanical timeout and cancellation; provider time does not advance the simulation.

**Stack:** Django, MySQL, Pydantic codex, SimPy 4.1.2, React, local System One with hosted Jev fallback.

**Spec:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0031](../../../docs/decisions/0031-purposeful-meal-seat-waiting.md).

**Execution Strategy:** `executing-plans`. The typed packet, SimPy ordering, durable activity transitions, provider behavior and UI projection share one frozen-choice contract and should be reviewed as one connected implementation. Obtain a fresh independent Luna review of the exact PR head.

## JIT refresh

Refreshed 11 December 2026 against v2 commit `b2cfcef9a30e9526a13d69a3e1eb0c9a432518c4`, after PR #79 and the PR #78 merge. The implementation now records a queue-entry event, freezes an owner-only queue context, and reconstructs SimPy requests from durable activity facts. Deadline is derived from `resource_requested_at` and the owner's persisted patience trait. Contract version is centralized at `world.codex.CONTRACT_VERSION == 29`; there is no schema migration, and `/api/health/` reports MySQL, SimPy and schema `current`. The first implementation pass fixed four observed contract gaps: queue-entry reconsideration was delayed by one boundary, early-return handling dropped scheduled interruptions, `_snapshot` omitted traits, and generic packet reason text incorrectly described all choices as scheduled staff breaks. A further run-data audit showed repeated scripted eat choices already received owner-scoped interruption evidence, but that evidence omitted the timeout cause and duration. Contract 29 adds `meal_seat_patience_expired`, elapsed wait seconds and service-window identity to the source-linked experience exposed to a later owner packet. Existing incompatible local runs were cleared through `clear_simulation_runs --yes` before testing version 29. Queue counts remain based on observed, owner-safe requests, not hidden kitchen state.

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

- [x] Trace `advance_to_next_boundary`, `freeze_decisions`, `_apply_boundary`, SimPy request reconstruction and current API person projection from merged code. Record the exact trigger path for a resource-queue join and timeout, including same-time ordering. Do not change behavior until the end-to-end path is understood. Current path: an untriggered SimPy request becomes `WAITING_RESOURCE`; no arrival event is emitted, so the boundary advances to release/deadline. `freeze_decisions` cannot include the open eater unless explicitly allowed and globally interruptible. This plan adds the causal owner wake at queue entry and restricts interruption to typed `seating` wait.
- [x] Confirm the old-run and local-schema procedure; check migrations and `/api/health/` before creating any disposable run. No migration is expected. The local schema is current on merged base; the documented reset command is available if frozen packet versions later conflict.

### Task 2: Define the typed wait and patience contract

- [x] Add typed `MealSeatWaitPolicy`, `MealSeatWaitOption` and an owner-only active-wait context containing wait reason, queue count ahead, request time and deadline. Add the option to decision packet union and validation. Increment the one canonical packet contract version.
- [x] Add `interruptible_wait_reasons` to the shared activity definition and declare eating interruptible only for `seating`; preparation and eating remain non-interruptible. Centralize the helper so rule eligibility, packet validation, task-review filters and interrupt application agree.
- [x] Add tests for normalized patience endpoints, duration bounds, no deadline reset after restart, invalid wait option owner/activity/status, and prohibition on interrupting `meal_preparation`.

### Task 3: Emit a queue-entry boundary for the owner

- [x] When a seat request is not immediately granted, append a causal queue-entry event with actor, activity, location, request time and queue count, without other diner details. Stop the engine at this same-time event so the owner can be frozen before later seat release or timeout.
- [x] In the boundary service, add only that owner to affected/open-activity candidates. Build count-ahead from durable same-location seating requests ordered by `(resource_requested_at, created_sequence, id)`; keep the count in the owner's frozen packet and person inspection only.
- [x] Prove one owner receives one request at queue entry, another waiter and a bystander receive none, and a queue event cannot expose identities or private state in API or provider criteria.

### Task 4: Make waiting and leaving meaningful choices

- [x] Include a typed `continue_waiting` option alongside currently feasible pressure-backed activities. Preserve all existing activity eligibility rules and use the normal frozen interruption context on alternatives.
- [x] Selecting `continue_waiting` leaves the activity/request/order state unchanged and records a causal decision outcome. Selecting an alternative cancels the seat request by interrupting only the `seating` wait, records the interruption, creates the alternative activity and causes no order or batch demand.
- [x] When `continue_waiting` is the only feasible choice, continue mechanically without creating a Jev/System One request. Extend provider instructions and scripted test provider only as needed for the new typed option.
- [x] Add negative tests that reject interruption during preparation/eating and prove a patience-expired waiter creates neither an order nor demand.

### Task 5: Enforce patience timeout and same-time ordering

- [x] Rebuild a timeout for each active unseated seat request from the persisted request time and owner's patience. Use SimPy events without persisting SimPy objects; cancel a timed-out request and emit a causal owner-specific timeout event that triggers reconsideration.
- [x] Define and test ties: a triggered seat request wins over a same-time patience timeout; close phase wins over a same-time grant; stable FIFO resolves simultaneous eligible arrivals. Test guest breakfast, lunch and dinner close and staff-break close.
- [x] Verify interrupted requests cannot be re-enqueued after reconstruction and stale/retried choices cannot double-cancel, duplicate events or create an order.

### Task 6: Expose truthful owner inspection

- [x] Add person-panel fields for their own current seat wait, count ahead, patience deadline/remaining time, later preparation wait and causal queue events. Keep run-level service counters aggregate only.
- [x] Do not present predictions as observed state. The UI distinguishes `waiting for a seat` from `waiting for food preparation`; it shows no queue identities and does not update a decision packet from later mutable state.
- [x] Add API tests proving one person's queue context is absent from every other person's detail and packet.

### Task 7: Validate recovery, replay and variation

- [x] Add falsifiable engine/service/API tests for wait choice, alternative cancellation, patience expiry, seat release, simultaneous request ordering, close/tie semantics, persisted-answer recovery, and recorded-choice replay without provider calls. The new timeout-reason tests were first run before their implementation and failed on the missing event/evidence fields, then passed after the change.
- [x] Run three scripted 100-person dinner traces with fixed seeds from 18:00 to 20:00. They produced 330-355 queue joins and 180-195 patience expiries per run, 12 orders and 8 served in each run, with 29-37 guests retrying five or more times. They found no same-second retry loop, but the scripted provider repeatedly preferred eating after timeout. This provider is heuristic, so the retries are a diagnostic to explain in context, not a calibrated behavioral score. The runs took 555-592 wall seconds each; the equivalent breakfast/lunch/staff-break close precedence is covered by deterministic engine tests. Full-day multi-window sensitivity remains in the later cutover gate, not this plan.
- [x] Complete one bounded real local-System-One run through at least one patience timeout. Run 196 (100 people, seed 846320123) reached 18:43:10 before being paused. It recorded 73 seat-wait timeouts and 384 decisions: 378 answered by local d1:3b and six routed to hosted Jev because the local choice count was one. A later frozen owner packet contained the exact reason, elapsed wait and dinner window; examples show real local choices to retry eating and to continue waiting. No provider or packet validation errors occurred. The largest local input was 15,039 tokens of 16,384, so context headroom is limited; this bounded run does not establish longer-run capacity or behavior quality. It is not a full meal-window or longitudinal acceptance run.
- [x] Inspect replayed packets, event payloads, state and API traces for equivalence; clearly report any limitation.
- [x] Run backend suite (`324` tests passed), migration drift (`No changes detected`), Django checks (no issues), frontend production build, `git diff --check`, and the live API health/contract check (`schema: current`, contract 29).

### Task 8: Close and publish

- [x] Update ADR/design/roadmap/feature map with evidence and limitations. Keep checkboxes accurate and inspect the live dashboard; it now identifies 7a.3b as the active implementation and reads the plan's live checkbox state.
- [ ] Request fresh exact-head independent review; resolve findings, rerun affected checks, and merge into `codex/version-2-simpy` only after green review and checks. Fast-forward the destination checkout, verify clean tree and current schema, and confirm dashboard-derived plan status.

## Exit condition

The slice closes when only the queue owner gets a frozen, identity-free seat observation; purposeful waiting and feasible alternatives have mechanically correct effects; patience expiry, ties, close, cancellation and FIFO are deterministic and recoverable; order creation remains atomic with seating; no call is made for a singleton wait; three seeded traces and one live-provider trace explain retry behavior and show no unbounded same-time choice cascade; person inspection explains seat versus preparation waits; and the bounded real local-provider run records provider/fallback outcomes. Repeating a grounded meal attempt remains allowed after timeout. This slice does not calibrate retry behavior or establish full-day provider context capacity.

## Research

- [SimPy shared resources](https://simpy.readthedocs.io/en/stable/topical_guides/resources.html) documents FIFO resource queues and request cancellation.
- [SimPy resource API](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html) documents request and resource event semantics.
- [SimPy Bank Renege example](https://simpy.readthedocs.io/en/4.1.0/examples/bank_renege.html) demonstrates a finite patience timeout racing a resource request. This plan must still define game-specific close precedence and owner-only observations.
