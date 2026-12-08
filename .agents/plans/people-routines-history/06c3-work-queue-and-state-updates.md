# 6c.3 Simulation Work Queue and State Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Keep long population measurements opt-in.

**Goal:** Compare equivalent scripted hotel runs across JSON/repeated copies, owned in-memory state, indexed MySQL current state with event history, and genuinely event-sourced MySQL state, measuring runtime, queries, bytes, memory, correctness, recovery and replay before recommending any production change.

**Architecture:** Keep snapshot v13 and the production worker unchanged. Compare four evaluator-only variants from the same immutable state and deterministic choices: (1) current JSON/repeated-copy engine; (2) exclusive in-memory working state removing only copies proven redundant behind an explicit ownership contract; (3) indexed MySQL entity state with local queued work, batched context reads and transactional deltas, with relational current state authoritative and event history retained; (4) append-only per-entity/domain event stream authoritative with relational query projection rebuildable from that stream. The database must address people, activities, locations, relationships, observations, decisions, scheduled work, tasks and events separately rather than store a monolithic world JSON. Persist a frozen boundary/request batch, release transactions during Jev evaluation, then validate ownership/version and atomically commit ordered answers, state changes, work and events. Measure behavior, query plans, wall time, memory, bytes and durable writes; this experiment does not select production architecture.

**Tech Stack:** Existing Python v13 simulation engine, Django timing-evaluation command, pytest, cProfile, existing PyMySQL dependency and an isolated MySQL 8.4 service; no Jev calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, sections `Time and scheduled events`, `Boundary ordering and conflicts`, `Durability, recovery and versions`, and `Timing, work scheduling and processing spike`.

**Execution Strategy:** `executing-plans` - queue maintenance, state mutation and replay all share one evolving snapshot contract; inline sequential execution makes differential checks easier to keep aligned than separate implementer handoffs.

## Global Constraints

- Snapshot v13 remains the only current version; do not edit production scheduler, clock, worker or persistence behavior in this spike.
- MySQL tables/adapters remain evaluator-only and isolated from application run data. Do not keep JSON snapshot and relational state as competing authorities; use relational current state with event history and checkpoints for this prototype.
- Tick/work-pass means a unit of engine work, not one simulated second or real-time interval. Multiple passes can occur at one game second; provider latency never advances game time.
- Compare alternatives from the same immutable seeded snapshot, event-driven clock, scripted decisions and deterministic RNG stream. Do not contact Jev.
- For the evaluator index, verify deterministic phase/key enumeration and freeze due Jev-equivalent requests before applying any selected choice in the underlying engine. Do not infer engine same-phase event order or RNG contention from index order.
- Enqueue only people whose decision eligibility is meaningfully changed. Passive observations remain records, not decisions. Coalesce multiple pending reasons per person without dropping their provenance.
- Scheduled work must be reconstructible from canonical snapshot data. Cancellation, rescheduling, stale events and duplicate delivery must not duplicate queue entries; a future queue-driven engine must also prove they cannot duplicate effects after recovery.
- Report per-boundary and total wall time, scan/queue work, deepcopy count and duration, decision requests, same-time passes, events, observer notices, task/movement outcomes and payload sizes. Separate measured algorithm work from profiler overhead.
- Generated outputs stay outside Git. Any long simulation is marked `integration` and excluded from the regular test path.
- Use typed indexed columns/relationships for independently queried or updated run/boundary identity, person state, activity, scheduled work, decisions, relationships, observations/knowledge, tasks, events and locations/connections. Keep variable validated domain details in typed JSON payloads.
- Release the transaction during Jev network waits. Persist frozen person-scoped requests and options first; validate the run/moment owner and version before atomically committing answers, state deltas, work items, events and boundary completion. Test stale responses, duplicate delivery, unfinished batches and restart/replay.
- Treat scheduled work, immutable events and persisted decision requests as distinct records. Work rows carry due simulated time, status, stable order, subject, causal ID and cancellation/version token. Group due items at one timestamp and route them through deterministic phase/handler categories; commit handled status with state deltas, emitted events, follow-on work and boundary completion so retries cannot apply effects twice.
- Use indexes and batched reads, inspect `EXPLAIN`; a view is a named projection, not automatically materialized or independently indexed. Add maintained summaries only when measured need justifies consistency costs.
- Include derived needs/progress from last value, rate and time, with threshold scheduling, rate changes and interruption. Avoid per-second person writes where state is unchanged.
- Evaluate repository/unit-of-work boundaries, stored procedures and narrow triggers only as measured alternatives. Keep database side effects visible and explainable; report transaction and lock contention.
- Compare relational current state plus event history with a genuinely event-sourced variant where append-only entity/domain records reconstruct people, activities, locations, relationships, observations/knowledge, scheduled work, decisions/answers, random state and events. Domain-event timelines that cannot rebuild state do not qualify. Use disposable projections/checkpoints for faster reads, replay recorded Jev packets and answers without provider calls, and measure projection rebuild, stream growth, recovery, replay and consistency.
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

### Task 3: Compare owned in-memory state and copy reduction

**Files:**

- Modify: `backend/simulation/timing_eval/runner.py`
- Create or modify: evaluator-only ownership adapter if current helper boundaries permit one
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Compare the baseline with an exclusively owned working-state variant, starting from an isolated clone and removing only copies proven redundant under an explicit ownership boundary.
- Verify source preservation, cross-trial isolation, event/RNG parity, restart and replay; report if no safe ownership seam permits a valid candidate.

- [x] Implement the smallest safe owned working-state candidate or document the concrete helper boundary that prevents one.
- [x] Compare wall time, copy counts/bytes, memory and behavior/replay parity with the repeated-copy baseline.

### Task 4: Prototype indexed MySQL-backed working state

**Files:**

- Create: evaluator-only MySQL entity store/schema under `backend/simulation/timing_eval/`
- Modify: `backend/simulation/timing_eval/runner.py` and opt-in timing command
- Test: `backend/tests/test_timing_eval_integration.py` and focused adapter tests

**Interfaces:**

- Store run and boundary identity/time/status/lease/version; typed person identity/role/age/gender/location/health/infection; activities; scheduled work; decisions; directed relationships; owner-specific observations and knowledge; tasks; ordered events and causal links; locations and connections as independently addressable records. Keep genuinely variable details in schema-validated JSON payloads.
- Relational current state is authoritative. Event history and periodic checkpoints support restart and replay; do not mirror the full world JSON as a competing truth.
- The event-sourced candidate uses an append-only per-entity/domain stream as its only authoritative state. Record entity upsert/delete deltas and recorded requests/answers; build relational tables as disposable projections. Ensure the stream can reconstruct schedule, random state, relationships, observations and current people, not only the visible narrative timeline.
- Batch reads for state and person-scoped context, record query counts/latencies/bytes, inspect `EXPLAIN`, and compare ordinary indexed queries with named views where useful. Add maintained summary tables only after a measured need and explicit consistency model.
- Persist the frozen boundary/request packet and choices before any Jev/provider wait; release the transaction while waiting. Persist answers, validate ownership/version, then commit ordered state changes, queue deltas, events and boundary status atomically.
- Distinguish pending/claimed/handled/cancelled scheduled work from immutable recorded events and decision packets. The durable loop groups same-time work, routes it through explicit phases, records actual outcomes and schedules consequences in the same transaction that marks work handled.
- Evaluate needs and activity progress from last value/rate/time and schedule thresholds/completions rather than write every person each second; test rate changes, resource conflicts and interruption.

- [x] Run the same bounded scenario, seed and scripted choices across all four state variants; include movement, completion, interruption and shared-resource conflict.
- [x] Verify ordered decision, event, RNG and outcome parity. Recover after an unfinished decision batch, reject stale/duplicate application, rebuild the event-sourced projection and replay from a committed checkpoint without repeating Jev calls.
- [x] Measure wall time, database query count/latency, rows and bytes read/written, peak memory, serialization/materialization cost, transactional writes and recovery/replay costs.
- [x] Compare append-only stream growth and projection rebuild/query cost against relational current state plus event history; confirm the event stream can reconstruct all authoritative simulation state.
- [x] Repeat the comparison on the bounded 100-person hotel; the 90-second scenario completed in practical time.
- [x] Keep the long MySQL evaluation integration-only and out of the normal suite.

### Task 5: Close the experiment and update roadmap

**Files:**

- Modify: `.agents/plans/people-routines-history/06c3-work-queue-and-state-updates.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/specs/event-driven-simulation.md` only to record measured constraints or a specific next evaluation question; do not record an unaccepted architecture as decided.

- [x] Compare implemented variants, include measurement limits, and recommend defer/refine/adopt without allowing runtime alone to outweigh behavior, atomicity, privacy, recovery or replay differences.
- [x] Keep the calm-hotel checkpoint open until a useful stretch of ordinary routines has been observed; keep stage 6d behind this check.
- [x] Run focused tests and explicit disposable-MySQL integrations; confirm the long MySQL evaluation remains excluded from default pytest, and run the exact PR-range `git diff --check`.

## Execution evidence

The 6c.2 baseline found scheduler/context collection at roughly 0.19 seconds over 24 boundaries, versus about 7.97 seconds in engine evolution for one seed and horizon. Profiling showed nested `deepcopy` dominates the profiled call tree, while the live worker's separate Jev wait benefits from bounded in-process concurrency. These measurements suggest state copying is a stronger first target than replacing 100-person scans, but they are seed- and scenario-specific. The expanded spike compares owned memory and indexed MySQL state without assuming either should replace the current engine.

Task 1 refresh, same seed/horizon/policy: the opt-in cProfile run took 38.94 wall seconds and reported 24 boundaries and 181 choices; the unprofiled 6c.2 baseline was 8.48 seconds. The first boundary gathered 100 decisions with 304 ms in scheduler/context preparation and 5.36 seconds in engine evolution under profile. A later boundary with one choice used 4.95 ms for preparation and 668 ms for evolution; a zero-choice boundary used 0.26 ms for preparation and 701 ms for evolution. Across the profile, `next_boundary` ran 21 times for 22 ms cumulative, `deepcopy` had 41,519 primitive calls and 36.81 seconds cumulative (inclusive recursive call count 24.26 million), and total profiled time was 39.02 seconds. cProfile materially inflates elapsed times; these measurements rank costs and distinguish opening from low-decision work, they are not a new unprofiled runtime estimate.

Task 2 refresh, three identical 100-person seed-61308, 1,800-second, scripted-policy runs: each produced 24 boundaries, 181 Jev-equivalent choices and 735 events. Wall time ranged from 7.66 to 7.98 seconds (median 7.92); scan scheduler/context preparation ranged from 177 to 185 ms; engine evolution ranged from 7.08 to 7.39 seconds. Queue candidates are reconstructed before the existing mutating scan prepares decisions. The queue and scan matched decision readiness and the next scheduled clock deadline on all 72 measured boundaries. Across each run it rebuilt 3,506 work items, found 191 decision candidates (181 eligible requests after filtering), coalesced 182 extra reasons, and encountered 8 zero-decision boundaries. Queue diagnostic cost ranged from 94.0 to 95.4 ms (median 95.0), including 33.9 to 37.8 ms rebuilding, 32.7 to 34.7 ms candidate filtering, and 7.0 to 7.6 ms for a second scheduled-deadline scan. The queue rebuild itself still scans the snapshot, so this is not an incremental-queue speedup claim. The comparison reports readiness and scheduled deadlines, not the engine's actual `time_after`; the engine can remain at the same second after immediate follow-up decisions. Within-phase queue key order is deterministic discovery order and may differ from the engine's participant order or RNG-driven contention. A production-oriented comparison would need event deltas/observer targeting and should measure gathered due work, phase ordering, decision batching/concurrency, ordered application and behavioral parity. Existing live worker timings already show in-process concurrent Jev waves, so Celery is not a demonstrated single-run critical-path fix; its plausible future value is dispatch across independent runs or hosts.

Prior ownership experiment: cProfile places full-state copies in the expensive engine path, and the observed call chain crosses v4 scheduling/rules, v8 family travel/intentions and v13 orchestration. An evaluator-only copy suppression failed its snapshot identity contract after removing five clones. This does not rule out an owned-state design; the refreshed experiment must either establish an explicit versioned ownership boundary and falsifiable isolation coverage or report the precise helper boundary that prevents a safe comparison.

Task 3-4 bounded comparison, seed 61308, 100 people, 90 simulated seconds, `food=1`, the same `calm_hotel_choice` policy: all variants produced 21 boundaries, 208 scripted choices and 634 events. JSON snapshot took 4.779 seconds and peaked at 23,981,111 traced Python bytes; owned memory took 0.642 seconds, elided 170 full-world copies and peaked at 7,243,316 bytes. Exact digests confirmed decisions, events, outcomes and RNG state match. MySQL relational current state took 55.217 seconds; the append-only entity/domain stream plus rebuildable projections took 71.036 seconds. Their final normalized entity state, decisions and events matched exactly. The relational variant issued 2,847 SQL operations and read 58,323,262 serialized bytes / 140,827 rows, writing 27,461,401 bytes / 20,966 rows; peak traced Python memory was 36,741,452 bytes. The stream variant issued 3,099 SQL operations and read 58,307,269 bytes / 140,828 rows, writing 54,793,003 bytes / 33,719 rows, including 12,753 stream records; peak traced Python memory was 36,714,029 bytes. MySQL query execution time summed to 8.98 and 9.01 seconds respectively; most loop wall time was Python state materialization/rules plus database round trips. Rebuilding stream projections, frozen decisions and event history took 4.54 seconds, reading 25,287 rows and 37,603,740 bytes, and writing 16,002 rows / 8,171,448 bytes; the rebuilt state, decisions and event history matched exactly, and the current lease token survived projection rebuild. Recovery stopped after request freeze, after one successful answer followed by a provider failure, after retrying only missing answers, and after one committed replayed boundary. It proved no transaction was held during decision evaluation, no saved answer was requested again, a fresh lease token fences a prior worker, stale/duplicate answer and commit attempts were rejected without changing state/events, and restart completed with exact JSON-engine decisions/events/outcomes/RNG parity.

These are one-run local measurements, not a general performance law. The baseline was in-memory Python and MySQL included indexed reads, transactional writes and JSON serialization/materialization; database loop wall time excludes schema creation and initial-state persistence. MySQL byte counts are serialized application-level payload estimates, not physical disk writes. Peak-memory measurements cover Python allocations, not MySQL server memory or durable storage. The isolated MySQL 8.4 container used tmpfs with binary logging disabled after a disposable-container run filled its binlog filesystem; no application database or historical run was touched. The event-source prototype atomically appends entity deltas, requests/answers, domain events and boundary commits and can rebuild its relational read projection, but it is an evaluator adapter rather than a production event-loop migration.

Recommendation: keep the production engine and in-process Jev waves unchanged. The owned-state result merits a separate, narrow ownership design and engine-level falsifiable isolation tests before production adoption; one 7.4x result does not prove every nested mutable object can safely be shared. Do not migrate live state to MySQL for this single-run design: materialization and transaction overhead outweighed copy savings here. Do not adopt full event sourcing now: it roughly doubled application-level writes and added projection/rebuild complexity without changing behavior or decision semantics. Retain the local future-event-list/worker-queue prototype as evidence; do not add Celery, a broker, an outbox, triggers or stored procedures without measured deployment or throughput requirements. Keep restart/replay and causal integrity as design requirements if durable state is reconsidered.

Prior ruling: keep the production clock, scheduler, state ownership and in-process Jev concurrency unchanged. The evaluator queue rebuild does not demonstrate a speed improvement because it still scans state. Existing provider calls are overlapped in bounded waves, so Celery is not demonstrated as a one-run latency fix; reconsider it for measured throughput across independent runs or hosts. The added owned-memory and MySQL prototypes must still establish the evidence needed for any future production decision. Provider latency must never advance simulation time.

The measurements are a single scripted seed and horizon, and the earlier live Jev concurrency-8 and concurrency-16 runs used different seeds, so they do not establish causal performance gains from higher concurrency. The queue comparison also adds diagnostic work on top of the production scan. These findings prioritize future work; they do not establish a general performance ratio or select a new architecture.
