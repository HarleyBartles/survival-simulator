# 6c.3 Simulation Work Queue and State Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Keep long population measurements opt-in.

**Goal:** Measure local work discovery and full-state copy costs, then define what further evidence a production scheduling or state-ownership change would need.

**Architecture:** Keep snapshot v13 and the production worker unchanged. Extend the isolated timing evaluator with a bounded work-queue candidate that separates scheduled events, activity/deadline completion and decision wakeups, merges multiple reasons per person, and supports cancellation/rescheduling and deterministic rebuild. Compare its discovery/dispatch cost with the current all-person scans, and use the same frozen states and scripted choices for behavior checks. Profile state copying separately; prototype fewer full-state copies only behind an evaluation seam and reject any variant that lets a trial mutate its source snapshot or changes event, decision, RNG or replay results. This is an exploratory measurement, not an accepted production architecture.

**Tech Stack:** Existing Python v13 simulation engine, Django timing-evaluation command, pytest and cProfile; no new runtime dependencies and no Jev calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, sections `Time and scheduled events`, `Boundary ordering and conflicts`, `Durability, recovery and versions`, and `Timing, work scheduling and processing spike`.

**Execution Strategy:** `executing-plans` - queue maintenance, state mutation and replay all share one evolving snapshot contract; inline sequential execution makes differential checks easier to keep aligned than separate implementer handoffs.

## Global Constraints

- Snapshot v13 remains the only current version; do not edit production scheduler, clock, worker or persistence behavior in this spike.
- Tick/work-pass means a unit of engine work, not one simulated second or real-time interval. Multiple passes can occur at one game second; provider latency never advances game time.
- Compare alternatives from the same immutable seeded snapshot, event-driven clock, scripted decisions and deterministic RNG stream. Do not contact Jev.
- For the evaluator index, verify deterministic phase/key enumeration and freeze due Jev-equivalent requests before applying any selected choice in the underlying engine. Do not infer engine same-phase event order or RNG contention from index order.
- Enqueue only people whose decision eligibility is meaningfully changed. Passive observations remain records, not decisions. Coalesce multiple pending reasons per person without dropping their provenance.
- Scheduled work must be reconstructible from canonical snapshot data. Cancellation, rescheduling, stale events and duplicate delivery must not duplicate queue entries; a future queue-driven engine must also prove they cannot duplicate effects after recovery.
- Report per-boundary and total wall time, scan/queue work, deepcopy count and duration, decision requests, same-time passes, events, observer notices, task/movement outcomes and payload sizes. Separate measured algorithm work from profiler overhead.
- Generated outputs stay outside Git. Any long simulation is marked `integration` and excluded from the regular test path.
- Do not add Celery or choose a durable queue/copy architecture in the measurement PR. Celery remains a separate deployment/throughput option, not a synonym for the local simulation work queue.

## Review Focus

- Two or more same-time reasons for one person must create one pending decision with each reason/source pair retained; passive notices must not make the person decision-due.
- The comparison must make any disagreement with the unchanged production scheduler visible. The current scheduler treats every pending observation as an interruption, including passive or decision-irrelevant notices; preserve this as a documented, tested baseline divergence for a later scheduler fix rather than claiming universal parity.
- A cancelled or rescheduled activity must not fire its old completion, including after queue reconstruction.
- Queue discovery must follow the documented phase and stable work-key order. A future queue-driven executor must separately prove within-phase event order, frozen decision batches, recovery and replay against the engine, including duplicate physical-effect prevention.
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

- [x] Add a deterministic small-scenario test proving timing/profile instrumentation leaves ordered events, choices, outcomes and RNG state unchanged.
- [x] Record the existing scan-and-copy baseline for the same 100-person seed and 30-minute event-driven scenario used in 6c.2; report actual per-phase work and profiler caveats.
- [x] Measure an opening wave and a later low-decision boundary separately so queue setup cost is not hidden by the initial 100-person decision wave.
- [x] Run `pytest -q tests/test_timing_eval.py` and `git diff --check`.

### Task 2: Prototype deterministic local work discovery

**Files:**

- Create: `backend/simulation/timing_eval/work_queue.py`
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- `WorkQueue.from_snapshot(state)` reconstructs due event, activity/deadline and decision-wakeup indexes from canonical snapshot data without retaining caller-owned mutable objects.
- `enqueue_decision(person_id, reason, source_event_id=None)` merges reasons for the same person and boundary while retaining ordered, deduplicated reason/source pairs.
- `schedule(key, time, phase, kind, person_id=None, payload=None)` replaces or schedules work with stable same-time ordering; `cancel(key)` invalidates stale generations; `pop_boundary()` returns all valid work at the earliest time ordered by phase and stable work key. This is deterministic discovery order, not a promise to reproduce same-phase engine event order or RNG-driven contention.
- An evaluator-only adapter compares candidates discovered from the pre-scan snapshot with the existing scheduler's eligible requests and next scheduled clock deadline. It does not drive engine execution or predict post-choice `time_after`; diagnostic and oracle costs are reported separately from production engine timing.

- [x] Add tests for same-time reason coalescing with source-pair preservation, passive observation without wakeup, stable queue-key enumeration, cancellation/rescheduling, stale generations, duplicate delivery and reconstruction from a JSON-serialized snapshot. The focused suite exposed and fixed a cancelled-activity boundary mismatch against `next_boundary`.
- [x] Implement the evaluator-only local queue and deterministic reconstruction; do not introduce Celery, external broker state, or production-path calls.
- [x] Build the candidate queue before the mutating scan, then compare eligible person IDs and the next scheduled clock deadline. Confirm diagnostic mode leaves the engine's decisions, event order, outcomes and RNG unchanged. Separately verify coalesced reason sets in the queue unit test. The diagnostic measures readiness and scheduled deadlines, not the engine's actual next advance after choices. This small run contains travel arrival, movement/activity completion and decisions; need-threshold and scheduled-task edge cases remain future differential coverage.
- [x] Benchmark queue reconstruction and filtering over the 100-person scenario, including rebuild cost and a later low-decision boundary; report queue entries, decision candidates, coalesced reasons and zero-decision boundaries.

The queue test is deliberately a reconstruction and differential prototype, not evidence that an incremental work queue will outperform scanning. It currently rebuilds from the snapshot every boundary, which means it scans state. The queue is built before the scan writes decision reasons, so it independently tests deadline and observation discovery. It compares the next scheduled clock deadline, not the engine's actual next advance after choices; the engine's `time_after` remains the observed outcome. Phase order and stable work-key order make discovery repeatable, but the queue does not model the engine's within-phase participant order or RNG-driven contention and does not execute or replay events. The current production scheduler treats any pending observation as an interruption, even if marked passive or decision-irrelevant; the evaluator queue follows the intended rule and its comparison exposes this as a readiness mismatch. The measured calm-hotel scenario had no such mismatches, but its parity result is scenario-specific. A future measured comparison should include work discovery, due-work gathering, engine processing, Jev request batching/concurrency and deterministic application, with simulated time unaffected by provider latency.

The currently implemented Jev worker already runs independent choice requests concurrently using a bounded in-process thread pool (8 requests per wave by default), then waits for that wave before applying the complete decision set and evolving the world. This gives the useful single-run parallelism for remote I/O without a broker. Moving those same requests to Celery would add task queue, result coordination and operational overhead; it could increase throughput across independent runs or hosts, but it would not parallelize the engine's sequential state evolution or remove the per-boundary barrier by itself. The existing live measurements do not justify adding Celery at this scale.

### Task 3: Assess the state-copy ownership boundary

**Files:**

- Review: profiled copy call chain across versioned simulation helpers
- Modify: this plan with the measured boundary and follow-up recommendation

**Interfaces:**

- Determine whether a safe copy reduction can be measured through an existing domain ownership seam without weakening snapshot isolation.
- If the clone boundary crosses helpers with independent ownership assumptions, stop the prototype and record the prerequisite for a separate design.

- [x] Trace the profiled copies to their versioned domain-helper boundaries and assess whether the evaluator has an existing ownership seam.
- [x] Do not suppress copies across v4, v8 and v13 helper boundaries in an evaluator monkeypatch. Record the result: a safe optimization requires an explicit versioned state-ownership contract and its own falsifiable isolation tests, so this spike does not implement a copy candidate.

### Task 4: Close the experiment and update roadmap

**Files:**

- Modify: `.agents/plans/people-routines-history/06c3-work-queue-and-state-updates.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/specs/event-driven-simulation.md` only to record measured constraints or a specific next evaluation question; do not record an unaccepted architecture as decided.

- [x] Compare the reconstructed queue and full-copy baseline, include measurement limits, and recommend defer for both production changes pending an incremental-queue design and explicit state-ownership contract.
- [x] Keep the calm-hotel checkpoint open until a useful stretch of ordinary routines has been observed; keep stage 6d behind this check.
- [x] Run focused tests, confirm the long evaluation remains excluded from default pytest, and run `git diff --check`.

## Execution evidence

The 6c.2 baseline found scheduler/context collection at roughly 0.19 seconds over 24 boundaries, versus about 7.97 seconds in engine evolution for one seed and horizon. Profiling showed nested `deepcopy` dominates the profiled call tree, while the live worker's separate Jev wait benefits from bounded in-process concurrency. These measurements suggest state copying is a stronger first target than replacing 100-person scans, but they are seed- and scenario-specific. This plan tests both dimensions independently and may conclude that a queue is premature at the current population size.

Task 1 refresh, same seed/horizon/policy: the opt-in cProfile run took 38.94 wall seconds and reported 24 boundaries and 181 choices; the unprofiled 6c.2 baseline was 8.48 seconds. The first boundary gathered 100 decisions with 304 ms in scheduler/context preparation and 5.36 seconds in engine evolution under profile. A later boundary with one choice used 4.95 ms for preparation and 668 ms for evolution; a zero-choice boundary used 0.26 ms for preparation and 701 ms for evolution. Across the profile, `next_boundary` ran 21 times for 22 ms cumulative, `deepcopy` had 41,519 primitive calls and 36.81 seconds cumulative (inclusive recursive call count 24.26 million), and total profiled time was 39.02 seconds. cProfile materially inflates elapsed times; these measurements rank costs and distinguish opening from low-decision work, they are not a new unprofiled runtime estimate.

Task 2 refresh, three identical 100-person seed-61308, 1,800-second, scripted-policy runs: each produced 24 boundaries, 181 Jev-equivalent choices and 735 events. Wall time ranged from 7.66 to 7.98 seconds (median 7.92); scan scheduler/context preparation ranged from 177 to 185 ms; engine evolution ranged from 7.08 to 7.39 seconds. Queue candidates are reconstructed before the existing mutating scan prepares decisions. The queue and scan matched decision readiness and the next scheduled clock deadline on all 72 measured boundaries. Across each run it rebuilt 3,506 work items, found 191 decision candidates (181 eligible requests after filtering), coalesced 182 extra reasons, and encountered 8 zero-decision boundaries. Queue diagnostic cost ranged from 94.0 to 95.4 ms (median 95.0), including 33.9 to 37.8 ms rebuilding, 32.7 to 34.7 ms candidate filtering, and 7.0 to 7.6 ms for a second scheduled-deadline scan. The queue rebuild itself still scans the snapshot, so this is not an incremental-queue speedup claim. The comparison reports readiness and scheduled deadlines, not the engine's actual `time_after`; the engine can remain at the same second after immediate follow-up decisions. Within-phase queue key order is deterministic discovery order and may differ from the engine's participant order or RNG-driven contention. A production-oriented comparison would need event deltas/observer targeting and should measure gathered due work, phase ordering, decision batching/concurrency, ordered application and behavioral parity. Existing live worker timings already show in-process concurrent Jev waves, so Celery is not a demonstrated single-run critical-path fix; its plausible future value is dispatch across independent runs or hosts.

Task 3 ruling: cProfile places full-state copies in the expensive engine path, but the observed call chain crosses v4 scheduling/rules, v8 family travel/intentions and v13 orchestration. An evaluator-only copy suppression failed its snapshot identity contract after removing five clones. Extending that monkeypatch would conceal ownership assumptions across helpers rather than establish safe state ownership. No copy candidate is included; any optimization should begin with an explicit versioned ownership boundary and falsifiable isolation coverage.

Decision: keep event-driven clock, current scan-based production scheduling, full-copy isolation and the existing in-process Jev concurrency unchanged. The spike verifies a queue's deterministic discovery contract but does not demonstrate a speed improvement because its snapshot rebuild still scans state. Do not add Celery for one-run simulation latency: provider calls are already overlapped in bounded waves, while the measured local critical path is engine evolution/copying. Reconsider a task broker if throughput across independent runs or remote worker capacity becomes a measured requirement. Queue maintenance should be reconsidered only with an incremental state-delta/observer interface and a benchmark that includes queue upkeep, decision batching, provider wait, deterministic answer application and same-time replay behavior. Provider latency must never advance simulation time.

The measurements are a single scripted seed and horizon, and the earlier live Jev concurrency-8 and concurrency-16 runs used different seeds, so they do not establish causal performance gains from higher concurrency. The queue comparison also adds diagnostic work on top of the production scan. These findings prioritize future work; they do not establish a general performance ratio or select a new architecture.
