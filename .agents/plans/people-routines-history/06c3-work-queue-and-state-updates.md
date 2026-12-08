# 6c.3 Simulation Work Queue and State Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Keep long population measurements opt-in.

**Goal:** Determine whether a deduplicated local work queue and safer state-update/copy strategy improve simulation processing while preserving event order, decisions, recovery and replay.

**Architecture:** Keep snapshot v13 and the production worker unchanged. Extend the isolated timing evaluator with a bounded work-queue candidate that separates scheduled events, activity/deadline completion and decision wakeups, merges multiple reasons per person, and supports cancellation/rescheduling and deterministic rebuild. Compare its discovery/dispatch cost with the current all-person scans, and use the same frozen states and scripted choices for behavior checks. Profile state copying separately; prototype fewer full-state copies only behind an evaluation seam and reject any variant that lets a trial mutate its source snapshot or changes event, decision, RNG or replay results. This is an exploratory measurement, not an accepted production architecture.

**Tech Stack:** Existing Python v13 simulation engine, Django timing-evaluation command, pytest and cProfile; no new runtime dependencies and no Jev calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, sections `Time and scheduled events`, `Boundary ordering and conflicts`, `Durability, recovery and versions`, and `Timing, work scheduling and processing spike`.

**Execution Strategy:** `executing-plans` - queue maintenance, state mutation and replay all share one evolving snapshot contract; inline sequential execution makes differential checks easier to keep aligned than separate implementer handoffs.

## Global Constraints

- Snapshot v13 remains the only current version; do not edit production scheduler, clock, worker or persistence behavior in this spike.
- Tick/work-pass means a unit of engine work, not one simulated second or real-time interval. Multiple passes can occur at one game second; provider latency never advances game time.
- Compare alternatives from the same immutable seeded snapshot, event-driven clock, scripted decisions and deterministic RNG stream. Do not contact Jev.
- Preserve physical-event, observation and decision phases; freeze all due Jev-equivalent requests before applying any selected choice; apply choices in stable order.
- Enqueue only people whose decision eligibility is meaningfully changed. Passive observations remain records, not decisions. Coalesce multiple pending reasons per person without dropping their provenance.
- Scheduled work must be rebuildable from persisted canonical state after restart. Cancellation, rescheduling, stale events and duplicate delivery must not cause duplicate effects.
- Report per-boundary and total wall time, scan/queue work, deepcopy count and duration, decision requests, same-time passes, events, observer notices, task/movement outcomes and payload sizes. Separate measured algorithm work from profiler overhead.
- Generated outputs stay outside Git. Any long simulation is marked `integration` and excluded from the regular test path.
- Do not add Celery or choose a durable queue/copy architecture in the measurement PR. Celery remains a separate deployment/throughput option, not a synonym for the local simulation work queue.

## Review Focus

- Two or more same-time events for one person must create one pending decision with every meaningful reason retained; passive notices must not make the person decision-due.
- A cancelled or rescheduled activity must not fire its old completion, including after queue reconstruction.
- Queue ordering must match the documented event phase and stable tie-break order; a decision batch must use one frozen pre-application snapshot.
- Rebuilding from a saved checkpoint must yield the same next work items and replayed outcomes as the original queue; duplicate insertion must not duplicate physical effects.
- A copy-optimized candidate must not mutate its source or share mutable nested person, event, schedule, RNG or task data across trial clones.

---

### Task 1: Capture scan and state-copy baseline

**Files:**

- Modify: `backend/simulation/timing_eval/runner.py`
- Modify: `backend/simulation/management/commands/evaluate_timing_models.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Extend `run_scenario(...)` boundary metrics with measured decision-scheduler preparation and engine-evolution durations; use opt-in cProfile statistics for the existing next-boundary discovery call rather than adding a duplicate scan or changing production engine signatures.
- Add an opt-in diagnostic profile mode to the existing command that reports the most expensive simulation functions, deepcopy call count/cumulative time, and estimated serialization bytes. Preserve the normal bounded default model list and keep `fixed_1s` explicit-only.

- [x] Add a deterministic small-scenario test proving timing/profile instrumentation leaves ordered events, choices, outcomes and RNG state unchanged; the test passed after cProfile was added.
- [x] Record the existing scan-and-copy baseline for the same 100-person seed and 30-minute event-driven scenario used in 6c.2; report actual per-phase work and profiler caveats.
- [x] Measure an opening wave and a later low-decision boundary separately so queue setup cost is not hidden by the initial 100-person decision wave.
- [x] Run `pytest -q tests/test_timing_eval.py` and `git diff --check` (10 tests passed; diff check clean).

### Task 2: Prototype deterministic local work discovery

**Files:**

- Create: `backend/simulation/timing_eval/work_queue.py`
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- `WorkQueue.from_snapshot(state)` reconstructs due event, activity/deadline and decision-wakeup indexes from canonical snapshot data without retaining caller-owned mutable objects.
- `enqueue_decision(person_id, reason, source_event_id=None)` merges reasons for the same person and boundary while retaining ordered provenance.
- `schedule(key, time, phase, kind, person_id=None, payload=None)` replaces or schedules work with stable same-time ordering; `cancel(key)` invalidates stale generations; `pop_boundary()` returns all valid work at the earliest time ordered by phase, time and stable ID.
- An evaluator-only adapter compares queue results with the existing scan-based scheduler and engine at each boundary. The scan oracle is for correctness and its cost is reported separately, never included in the queue-only timing claim.

- [ ] Add failing tests for same-time reason coalescing, passive observation without wakeup, stable equal-time ordering, cancellation/rescheduling, stale generations, duplicate delivery and reconstruction from a serialized snapshot.
- [ ] Implement the local queue and deterministic reconstruction; do not introduce Celery, external broker state, or production-path calls.
- [ ] Run tests against scripted arrival, activity completion, need threshold and work-task due events. Assert eligible person IDs, reason sets, next game time, event digest and outcomes match the scan oracle.
- [ ] Benchmark discovery and queue-maintenance costs over the 100-person scenario, including initial build/rebuild cost and low-decision boundaries; report inspected state, queue entries, reasons merged and empty work passes.

### Task 3: Measure owned-state and copy candidates

**Files:**

- Create or modify: `backend/simulation/timing_eval/state_updates.py`
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Provide an evaluator-only strategy seam for the existing full-copy baseline and a candidate that reduces redundant cloning only when the evaluator proves it owns the working snapshot.
- Each strategy returns an independent state and ordered events. The source snapshot remains byte-for-byte unchanged, and all random-state changes stay on the returned state.

- [ ] Add failing tests that mutate nested person knowledge, relationships, observations, task payloads, scheduled events and RNG state in a candidate result and prove the initial state and sibling trial remain unchanged.
- [ ] Compare copy count, cumulative copy time, peak allocation estimate, total engine time, events, choices, outcomes, task progress and movement for repeated identical trials.
- [ ] If a safe owned-state prototype cannot use existing domain seams without changing production behavior, record that boundary and recommend a separate implementation plan rather than broadening this spike.

### Task 4: Close the experiment and update roadmap

**Files:**

- Modify: `.agents/plans/people-routines-history/06c3-work-queue-and-state-updates.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/specs/event-driven-simulation.md` only to record measured constraints or a specific next evaluation question; do not record an unaccepted architecture as decided.

- [ ] Compare the queue and copy candidates with the scan/full-copy baseline, include repeat variability and measurement limits, and recommend retain, defer or prototype further for each dimension separately.
- [ ] Keep the calm-hotel checkpoint open until a useful stretch of ordinary routines has been observed; keep stage 6d behind this check.
- [ ] Run focused tests, confirm the long evaluation remains excluded from default pytest, and run `git diff --check`.
- [ ] Receive a fresh exact-head subagent review; resolve any findings and merge only after focused validation and review are green.

## Execution evidence

The 6c.2 baseline found scheduler/context collection at roughly 0.19 seconds over 24 boundaries, versus about 7.97 seconds in engine evolution for one seed and horizon. Profiling showed nested `deepcopy` dominates the profiled call tree, while the live worker's separate Jev wait benefits from bounded in-process concurrency. These measurements suggest state copying is a stronger first target than replacing 100-person scans, but they are seed- and scenario-specific. This plan tests both dimensions independently and may conclude that a queue is premature at the current population size.

Task 1 refresh, same seed/horizon/policy: the opt-in cProfile run took 38.94 wall seconds and reported 24 boundaries and 181 choices; the unprofiled 6c.2 baseline was 8.48 seconds. The first boundary gathered 100 decisions with 304 ms in scheduler/context preparation and 5.36 seconds in engine evolution under profile. A later boundary with one choice used 4.95 ms for preparation and 668 ms for evolution; a zero-choice boundary used 0.26 ms for preparation and 701 ms for evolution. Across the profile, `next_boundary` ran 21 times for 22 ms cumulative, `deepcopy` had 41,519 primitive calls and 36.81 seconds cumulative (inclusive recursive call count 24.26 million), and total profiled time was 39.02 seconds. cProfile materially inflates elapsed times; these measurements rank costs and distinguish opening from low-decision work, they are not a new unprofiled runtime estimate.
