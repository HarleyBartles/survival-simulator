# Plan 05c: Reusable activity lifecycle and outcomes

Status: complete, merged in PR #56 at `f6eefa3` after a fresh exact-head review.
Implementation base: v2 merge `29a1e30` (PR #55)
Roadmap: [Version-two roadmap](../../../docs/v2/roadmap.md), Stage 5c
Governing constraints: [Simulation invariants](../../../docs/v2/simulation-invariants.md), especially 1, 6-8, 10-13, 15-16

## Rulings

- Ruling: interruption-source persistence is deferred; this slice tests the engine's existing explicit interruption input and the durable boundary commit path separately. The current hotel has no production mechanic that schedules an interruption, and adding an unused interruption API would expand the slice without a caller. The cost if wrong is a follow-up adapter when Stage 6/7 introduces the first real interruption source.
- Ruling: use focused SimPy phase fixtures plus fixed-seed Django service tests as the bounded mechanics evaluation, rather than one combined end-to-end run. The engine reconstructs its SimPy environment at every durable boundary, so fixtures expose phase ordering and resource ownership more directly while service tests prove persistence and decision wakeup.

## Purpose

Make the current shared activity path reliable across travel, shared-resource waiting, service, completion and interruption. A person's chosen activity must either complete under its declared mechanics or leave a durable, understandable outcome that lets the person make a grounded next choice. Keep this a shared lifecycle for guest and future staff activities, not a housekeeping/cooking script.

## JIT baseline and evidence

At base `29a1e30`, v2 uses Pydantic catalogs in `world/codex.py`, SimPy event processes in `world/engine.py`, and durable `Activity` and `WorldEvent` records in `world/models.py`. An activity advances through route legs and service; a shared SimPy `Resource` can put it in `waiting_resource`. The engine applies completion effects only at completion and retains an intention across interruption. `advance_run` persists events and state atomically and freezes another decision for people named by completion, interruption or pressure events.

Known gap from source inspection: interruption while a process is queued for a SimPy resource has no service-stage deadline. The current catch path derives remaining work from that missing deadline and can incorrectly replace the unstarted service duration with zero. The queued resource request is cancelled, but this phase has no focused persistence-level proof. The engine accepts test/runtime interruption inputs, while the current hotel has no production feature that schedules an interruption. This plan validates and persists that seam without inventing an outbreak or staff failure rule.

SimPy 4.1.2 documents `Process.interrupt()` and requires callers to cancel pending resource requests when abandoning them; its resource examples show release resuming the next queued process. Preserve SimPy for generic event and resource mechanics. Add no library and no general-purpose rule DSL: typed eligibility and outcomes stay in the existing Pydantic codex and application boundary until a concrete activity needs more structure.

## Scope and boundaries

- Make execution outcomes explicit and durable: completed, interrupted or failed. A resource wait is a live phase, not a terminal outcome. Preserve the existing cancelled status for pre-execution cancellation; do not add a second cancellation policy here.
- Completion is the only outcome that applies declared completion effects. Ongoing rates apply only while in the running service phase, never while travelling, queued, interrupted, failed or cancelled.
- Interruption during travel preserves the active leg's remaining time and does not move the person to its destination. Interruption while queued cancels the resource request, preserves the full unstarted service duration and releases no resource it does not own. Interruption during service preserves its remaining service time. An interrupted activity is terminal in this slice; a later decision may start a new attempt, with no automatic retry or arbitrary attempt cap.
- Failure is recorded only when a concrete engine feasibility check says a selected activity cannot proceed (for example its declared offering is unavailable when execution begins). It applies no completion effect and returns the affected person for a new choice. Do not invent random breakdowns, stock depletion, infection, injury, staff duty, consent or resource outage behavior in this slice.
- Do not silently map interruption/failure to cancellation. The existing cancelled status does not apply completion effects.
- Persist activity status and an immutable causal event that identifies activity, outcome, reason, person and originating decision. A failed/interrupted person's next options must still be generated from their current drives, intention, knowledge, reachability and access.
- Keep provider requests outside logical time and preserve atomic boundary commit, same-time ordering, resource FIFO, frozen packets, replay evidence and ownership checks.
- Update API/UI only where needed to make the new terminal outcome and cause visible. Do not add a generic event browser or redesign the map.

## Acceptance

- An interrupted travel, queued-resource and running-service activity is distinguishable from completion and failure, with accurate remaining work for its phase.
- A queued interruption cancels the pending SimPy request, allows the next valid FIFO request to acquire the released capacity when available, and never applies service effects.
- A completed activity applies its completion effect exactly once; an interrupted, failed or cancelled activity never does. Service-rate pressure integration stops at its true interruption/failure time.
- A concrete infeasibility produces a durable `activity_failed` outcome with a stable reason and causal activity/decision link, without crashing the whole run or presenting success. The affected person receives at most one frozen decision at that boundary, and no impossible identical choice is reoffered while its supporting condition remains false.
- State, outcome event and newly frozen decision commit atomically. A forced failure during decision freezing leaves time, activity status and event history unchanged.
- Existing resource FIFO, travel leg occupancy, same-time event order, deterministic pressure arithmetic and intention-on-completion semantics remain intact.
- No arbitrary randomness, hard retry cap, generic wait option, hidden state leakage, or activity-specific scattered choice switch is introduced.
- New negative tests are behaviorally discriminating and are demonstrated failing when the specific invariant is broken, then restored. Do not add change-detector tests.

## File map

- `world/codex.py`: canonical activity outcome and failure-reason vocabulary only if it is used by engine, persistence and event projection.
- `world/models.py` and a new `world/migrations/`: durable terminal status/reason representation; do not store duplicate truth derivable from `WorldEvent`.
- `world/engine.py`: phase-specific timing, interrupt/failure semantics, resource request ownership and typed outcomes.
- `world/services.py`: include persisted activity context in the engine snapshot; atomically save terminal state/events; wake only affected decision owners; preserve the original decision link.
- `world/test_engine.py`: phase/outcome tests, FIFO/resource cancellation and exact effects/rates.
- `world/test_services.py` and `world/test_api.py`: persistence, causal links, rollback, next-choice behavior and truthful inspectability.
- `world/test_codex.py` or `world/test_rules.py`: validate any new typed outcome catalog and ensure no ineligible option is introduced by failure handling.
- `frontend/src/App.jsx` and adjacent CSS only if the existing activity/event display hides the durable outcome or its reason.
- `docs/v2/roadmap.md`, `docs/v2/feature-map.md`, and this plan: report only outcomes verified by implementation and bounded runs.

## Tasks

### Task 1: Define the shared lifecycle contract

- [x] Inspect all activity status, stage, due-time, outcome and event consumers in backend, API and UI; record any conflict with the scope as a ruling in this plan.
- [x] Add typed status, stage, event and failure-reason values for the exercised lifecycle, centralizing shared vocabulary.
- [x] Add a discriminating test for an offering that becomes unavailable before service: the original engine continued and reported success at time 900; expected behavior is a failure event at the time and place observed, with no completion effect.
- [x] Implement and persist the failure status; existing event payload stores the reason and open-activity queries exclude terminal work.
- [x] Run focused engine and model/service tests; migration state is current and API/event payload remains inspectable.

### Task 2: Correct phase-aware interruption and recovery

- [x] Add focused checks for interruption during travel, resource wait and service, including exact remaining seconds and unchanged destination/effects.
- [x] Implement phase-specific remaining-work calculation and resource request cancel/release behavior; retain SimPy ordering and FIFO semantics.
- [x] Verify the interrupted person's durable outcome opens a decision for that owner, preserving the causal decision and remaining activity work.
- [x] Demonstrate the queued-resource test fails both when remaining service preservation is removed (`0 != 10`) and when cancellation is removed (resource queue length `2 != 1`), then restore and pass both.

### Task 3: Persist causal outcomes atomically and expose them

- [x] Map completed/interrupted/failed engine outcomes to durable activity state and `WorldEvent` payloads with activity ID, stable outcome/reason, source activity and original causal decision.
- [x] Add a transaction-level test that forces downstream decision freezing to fail and proves failed activity state, logical time, events and boundary all roll back together.
- [x] Keep activity outcomes and reason in the existing API payload; show `reason_code` on the current causal-history timeline without inventing a prediction.
- [x] Confirm exactly one affected-person decision per outcome boundary and that unaffected people receive none.

### Task 4: Validate and close Stage 5c

- [x] Run targeted tests with witnessed RED/GREEN checks, full `world` suite, migrations and Django checks, `git diff --check`, and frontend lint/build.
- [x] Exercise travel, a contended shared resource, completion, interruption and failure across focused SimPy fixtures and fixed-seed Django service tests. Inspect event order, causal links, affected decisions and remaining work. This is bounded mechanics evidence, not behavior calibration.
- [x] Refresh feature map and roadmap from exact code/test evidence. Keep staff duties, request queues, degradation and production outbreak interruption sources pending until their own slice.
- [x] Obtain a fresh independent exact-head review, resolve findings, confirm required checks green, merge into `codex/version-2-simpy`, and fast-forward the integration checkout.

## Review focus

- Can a `waiting_resource` process be interrupted without retaining a zombie request, losing its unstarted service duration, or releasing another actor's slot?
- Can failure be emitted only from a concrete eligibility fact, with no effects and no false claim of success?
- Does each outcome keep a usable causal link from the initiating decision to the activity and result?
- Are activity phase rates and completion effects applied over exactly the elapsed service time?
- Does the outcome wake only people who can meaningfully reconsider, and can they learn of their own action failure without receiving hidden world state?
- Did this add a generalized rule mechanism or a future-facing special case without a present scenario need?

## Research and library choice

- [SimPy process interaction](https://simpy.readthedocs.io/en/stable/topical_guides/process_interaction.html) documents process interruption and the `Interrupt` exception.
- [SimPy resources API](https://simpy.readthedocs.io/en/stable/api_reference/simpy.resources.html) documents canceling pending requests when an interrupt aborts a resource request; [shared resources tutorial](https://simpy.readthedocs.io/en/stable/simpy_intro/shared_resources.html) describes release resuming queued requests.
- Use the installed SimPy package for discrete-event/resource mechanics. Pydantic remains the vocabulary validation layer. These sources support the boundary mechanics but do not establish hotel-specific failure rates or interruption behavior.
