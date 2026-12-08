# Incremental due-work queue prototype Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Determine whether an incrementally maintained in-memory work index can reduce decision discovery cost in the owned-state simulation without changing deterministic behavior or person-specific decision context.

**Architecture:** Keep the canonical simulation state authoritative. Build an evaluator-only due-work index once from the initial snapshot, then update it from explicit boundary work deltas rather than rebuilding it from the world or calling the all-person scan to choose candidates. At each boundary, freeze candidate IDs and their full individual Jev-shaped packets from the same state snapshot, resolve scripted answers, then apply outcomes in the existing deterministic order. The full scan remains an independent correctness oracle. The index is disposable and can be reconstructed from a persisted boundary snapshot; it is not production state.

**Tech Stack:** Python 3.12, Django timing-evaluation command, owned v13 state, existing deterministic scenario and `WorkQueue`; no Jev or database calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, sections `Simulation processing`, `Time and scheduled events`, `Decision eligibility and activities`; ADR-0013; `.agents/plans/people-routines-history/roadmap.md` stage 6c.7; 6c.6 measurement findings.

**Execution Strategy:** `executing-plans` - implement the evaluator index, boundary delta feed, parity oracle and measurements as one bounded prototype. The code path remains explicit and opt-in; the live worker continues using the current scan.

## Global Constraints

- The live worker continues to use owned state and the current decision scheduler. No production scheduler replacement, Celery, broker, database, external Jev call or provider concurrency change.
- The world snapshot remains authoritative. The queue contains identifiers, due times, phases, cancellation generations and provenance only; it cannot supply hidden facts to Jev.
- A boundary's candidates and complete person-specific packets are frozen before scripted choices are applied. Multiple requests at a boundary must not see one another's outcomes.
- Same-time physical events, observations and decision phases retain existing engine order. Queue ordering is an index order and cannot reorder physical resolution or RNG consumption.
- Queue changes must be explicit, inspectable boundary deltas (scheduled work added/cancelled/rescheduled, affected people and their decision relevance). Do not diff or re-scan all people on every boundary and call that incremental.
- Passive observations remain distinct from decision wakeups. Multiple relevant reasons coalesce per person while retaining source IDs; each person sees only their own observations.
- Stale work is rejected through stable identity and generation/version tokens. Paused-run recovery reconstructs the index from the canonical checkpoint; replay uses recorded answers and does not repeat provider calls.
- If current event/state transitions cannot provide complete deltas without an all-world scan, stop the performance claim, record the missing delta contract and keep the scan. Correctness takes precedence over speed.
- Keep long benchmarks and profiles under `Z:\_agent-scratch\survival-simulator`, outside the repository and regular test path.

## Review Focus

- The measured queue path demonstrably bypasses full-population decision discovery; make the scan fail loudly in a focused test while the queue path still prepares the expected requests.
- Every meaningful decision wakeup and future deadline is represented by deltas; compare against the scan at each boundary in a separate oracle run.
- Frozen packets, decisions, events, outcomes and RNG remain identical in scripted queue and scan runs, including a same-time shared-world conflict.
- The update feed never turns passive notice into a wakeup, leaks another person's knowledge or loses source provenance.
- Report index maintenance, candidate selection and full-run costs separately. Do not infer an incremental speedup from 6c.6's rebuilt queue.
- Recommend a production design only if repeatable end-to-end improvement justifies the maintenance and recovery complexity; otherwise keep the scan.

---

### Task 1: Specify and expose complete boundary work deltas

**Files:**

- Modify: `backend/simulation/domain/v13/simulation.py` and the smallest underlying transition modules needed to report affected people.
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: focused domain and evaluator tests.

**Interfaces:**

- Consumes: deterministic boundary results, existing typed world events, frozen decision requests and owned-state transitions.
- Produces: a sidecar `BoundaryWorkDelta` for scheduled-work changes and decision-relevant affected people/reasons, separate from the narrative event log.

- [ ] Trace writes to `schedule`, activity end/review times, `next_decision_at`, decision reasons, pending observations, tasks and urgent-need thresholds; list all engine paths that can make a person newly eligible.
- [ ] Measure every all-person readiness/eligibility scan, including `prepare_decisions_v13`, `has_due_decision_v4` inside `evolve_moment_v4`, and `prepare_decisions_v2` checks inside `advance_v2`. The 19.4% from 6c.6 measures only outer decision collection plus `next_boundary`, not these nested scans.
- [ ] Add the smallest explicit sidecar delta contract needed for those writes. Include stable source event IDs, owner/person IDs, due time, kind, phase and generation/cancellation identity. Keep passive observations marked as non-waking.
- [ ] Make observation resolution report the affected recipients and relevance that it already determines; do not infer eligibility from event actors alone.
- [ ] Prove that collecting deltas adds no world scan and does not mutate public event payloads or person knowledge. If that cannot be proven, stop this plan here and document the required engine contract instead of implementing a queue speed claim.
- [ ] Add falsifiable tests for work creation, cancellation/reschedule, passive notices, material wakeups, activity completion, urgent needs, task changes and same-time events; show each negative test fails for a missing or stale delta.

### Task 2: Add a genuinely incremental evaluator index

**Files:**

- Add: `backend/simulation/timing_eval/incremental_work_index.py` (or another focused evaluator module if code inspection shows a better location).
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: focused queue and evaluator tests.

**Interfaces:**

- Consumes: the initial canonical state and `BoundaryWorkDelta` from Task 1.
- Produces: due items in stable `(simulated time, phase, stable sequence)` order and deduplicated due-person IDs with reason/source provenance.

- [ ] Seed the index once from the initial state; after that update only from explicit deltas. Keep references/keys only, never copied world objects.
- [ ] Implement deterministic schedule, cancel, reschedule, stale-generation discard, reason coalescing and checkpoint reconstruction.
- [ ] Separate future scheduled work, passive observations and decision wakeups. Future work does not wake a person early; passive observations remain history only.
- [ ] Add an opt-in timing-evaluator mode whose decision candidate discovery uses only the index. Prepare full packets for those candidate people from one frozen boundary state, preserving existing request ordering and options.
- [ ] In a focused test, make the all-person discovery function raise if called and prove the opted-in queue pathway still discovers and prepares the due person. This establishes the intended code path is actually used.
- [ ] Keep the scan as a separate oracle mode that compares candidate IDs, complete requests, next scheduled boundary and source reasons at every boundary without feeding the queue run.

### Task 3: Prove parity, privacy and recovery

**Files:**

- Modify: `backend/tests/test_timing_eval.py`
- Add/modify: focused `backend/tests/test_work_queue.py` if separation improves clarity.

- [ ] Add a small two-person same-time encounter/shared-resource scenario. Assert both decision packets are frozen before either choice applies, and preserve current event/RNG ordering.
- [ ] Cover schedule, cancel/reschedule, activity finish, interruption, family travel or visit, urgent need, relevant danger observation, passive motion observation and task completion.
- [ ] Assert exactly one request per due person, all applicable reasons remain present, and one person's observations never appear in another person's packet.
- [ ] Checkpoint and reconstruct the index at a boundary, then compare the resumed scripted run's decisions, events, outcomes and RNG state with uninterrupted queue mode and scan mode.
- [ ] Demonstrate test failures by removing one delta/update at a time and restoring it; do not add change-detector tests.
- [ ] Keep regular tests short and deterministic; no paid Jev calls or 30-minute population runs in pytest.

### Task 4: Compare scan and incremental index

**Files:**

- Modify: this plan with concise measurement findings.
- Modify: `.agents/plans/people-routines-history/roadmap.md` with the recommendation and next dependency.

- [ ] Compare current scan and incremental-index modes on the same seed-61308, 100-person, 1,800-second event-driven scenario with identical scripted choices; run at least three unprofiled repeats per mode.
- [ ] Record decision candidate checks, actual decision packets, index update time, due-item selection time, next-boundary discovery time, full-run wall time, boundary and event counts, queue size, memory/copy metrics and storage bytes.
- [ ] Run a separate scan-oracle parity pass; record mismatches and prove exact ordered decisions, events, outcomes and RNG state. Measure Jev-equivalent requests only; no provider calls.
- [ ] Run a scale check with the same world mechanics at 100 and 500 people if the generator supports it without changing behavioral rules; distinguish synthetic scaling from the reference hotel scenario.
- [ ] Use cProfile only for hot-function ranking. Report unprofiled repeated wall time separately and include the queue update/maintenance cost rather than just candidate selection.
- [ ] Propose a production follow-up only if there are zero parity/privacy/recovery mismatches and median full-run wall time improves by at least 10% at 100 people or the larger measured population, without unacceptable memory growth. Otherwise recommend keeping the scan and record when to reopen.
- [ ] Do not choose persistent database queue state, distributed workers or event sourcing in this prototype. If a later production choice constrains architecture, add its ADR then.

### Task 5: Close out the prototype and keep the roadmap accurate

- [ ] Update checkboxes and roadmap from measured evidence; leave raw results out of Git.
- [ ] Obtain fresh exact-head subagent review, address findings and merge only on explicit approval; then fast-forward `main`.
- [ ] Run `git diff --check`; keep long measurements outside regular test execution.

## Acceptance

- The opt-in queue path chooses due people without running the all-person decision-discovery loop after initial seeding.
- Explicit boundary deltas cover every measured eligibility change; unexplained or missed wakeups fail the scan oracle.
- Queue and scan produce identical frozen request data, decisions, events, outcomes and RNG state, including pause/recovery and replay.
- Performance results include queue maintenance and show whether full-run gains justify the complexity; no live scheduler adoption is implied.
