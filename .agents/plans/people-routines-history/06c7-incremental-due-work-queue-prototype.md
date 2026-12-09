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
- Queue changes must be explicit, inspectable boundary deltas (scheduled work added/cancelled/rescheduled, affected people and their decision relevance). Do not diff or re-scan all people on every boundary and call that incremental. Current schedule records contain time, kind, subject, payload and a stable ID, but no explicit processing phase or generation token; preserve the existing `(time, event ID)` order for this prototype and do not invent phases before tracing the engine's actual resolution order.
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

## Critical-path map from the first implementation pass

- `prepare_decisions_v13` delegates to `prepare_decisions_v4`, which synchronizes concerns and scans all people to check eligibility and build only eligible packets.
- `evolve_moment_v4` performs another all-person `has_due_decision_v4` readiness scan after applying a choice batch.
- `_advance_without_routine` scans people for activity, decision and need deadlines, then again for need accumulation, arrivals, activity completion and the post-boundary `prepare_decisions_v2` readiness check. This work is inside engine advancement and is distinct from outer candidate selection.
- `next_boundary` checks the scheduled events and task deadlines, scans people for activity/decision times, then calls `next_need_boundary`, which scans people again. The evaluator records outer boundary lookup separately.
- `capture_observations` already scans the local people collection to resolve notices; the sidecar adds writes while those loops run and must not add another world pass. A focused scan-count test covers this contract.
- The current implementation reports person changes, decision wakeups, passive observations, scheduled-event deltas and task event IDs. It does not yet provide a complete per-person need-rate/deadline delta or a named processing phase/generation contract. Finish that mapping before asserting that an incremental index can replace all discovery work. The queue can improve only the measured discovery it actually bypasses; other advancement scans and state updates remain in end-to-end cost.

---

### Task 1: Specify and expose complete boundary work deltas

**Files:**

- Modify: `backend/simulation/domain/v13/simulation.py` and the smallest underlying transition modules needed to report affected people.
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: focused domain and evaluator tests.

**Interfaces:**

- Consumes: deterministic boundary results, existing typed world events, frozen decision requests and owned-state transitions.
- Produces: a sidecar `BoundaryWorkDelta` for scheduled-work changes and decision-relevant affected people/reasons, separate from the narrative event log.

- [x] Trace writes to `schedule`, activity end/review times, `next_decision_at`, decision reasons, pending observations, tasks and urgent-need thresholds; list all engine paths that can make a person newly eligible. The paths are `v4/schedule.py`, `rules.py`, `travel.py`, `interruptions.py`, `pressure.py`, and `v13/simulation.py`; activity/task transitions update their owner, observation capture identifies recipients, and urgent-need crossings occur during elapsed-time advancement.
- [x] Measure every all-person readiness/eligibility scan, including `prepare_decisions_v13`, `has_due_decision_v4` inside `evolve_moment_v4`, and `prepare_decisions_v2` checks inside `advance_v2`. The 19.4% from 6c.6 measures only outer decision collection plus `next_boundary`, not these nested scans. The timing evaluator now reports nested scan calls and elapsed time separately.
- [x] Add the smallest explicit sidecar delta contract needed for those writes. It records person/source IDs, schedule IDs and snapshots with due time/kind/payload, task references, and separate passive versus decision-waking observations. Queue phases and generation tokens remain evaluator-index metadata: the engine schedule has no phase field and exposes stable IDs for cancellation. Keep this limitation explicit for any production queue design.
- [x] Make observation resolution report the affected recipients and relevance that it already determines; do not infer eligibility from event actors alone. The sidecar records relevant wakeups with event IDs and passive notices separately; a scan-count test proves the sidecar does not add another population pass.
- [x] Prove that collecting deltas adds no world scan and does not mutate public event payloads or person knowledge. The observation scan-count test compares delta-on/off capture, and payload/privacy assertions prove only the relevant recipient receives the notice.
- [x] Add falsifiable tests for schedule addition, cancellation and reschedule, passive notices, material and room-access wakeups, activity completion, urgent needs, task changes and same-time events. Delta and queue behavior tests failed when the relevant method or candidate discovery was removed or replaced by a full scan.

### Task 2: Add a genuinely incremental evaluator index

**Files:**

- Add: `backend/simulation/timing_eval/incremental_work_index.py` (or another focused evaluator module if code inspection shows a better location).
- Modify: `backend/simulation/timing_eval/runner.py`
- Test: focused queue and evaluator tests.

**Interfaces:**

- Consumes: the initial canonical state and `BoundaryWorkDelta` from Task 1.
- Produces: due items in stable `(simulated time, phase, stable sequence)` order and deduplicated due-person IDs with reason/source provenance.

- [x] Seed the index once from the initial state; after that update only from explicit deltas. Keep references/keys only, never copied world objects. No full people scan is used for candidate selection after seeding; people whose earlier decision had no feasible option are retried from a deferred candidate set at later boundaries.
- [x] Implement deterministic schedule, cancel, reschedule, stale-generation discard, reason coalescing and checkpoint reconstruction. Generations guard index-local replacement/cancellation; engine schedule identity remains its stable event ID.
- [x] Separate future scheduled work, passive observations and decision wakeups. Future work does not wake a person early; passive observations remain history only.
- [x] Add an opt-in timing-evaluator mode whose decision candidate discovery uses only the index. Prepare full packets for those candidate people from one frozen boundary state, preserving existing request ordering and options; the engine's event and need boundary selection remains unchanged.
- [x] In a focused test, make the all-person discovery function raise if called and prove the opted-in queue pathway still discovers and prepares the due person. This establishes the intended code path is actually used.
- [x] Keep the scan as a separate oracle mode. Separate scan and incremental runs compare flattened time-ordered decisions and full request digests (including each boundary and person), events, outcomes and RNG. The engine boundary clock is shared and intentionally not replaced by this candidate-only prototype.

### Task 3: Prove parity, privacy and recovery

**Files:**

- Modify: `backend/tests/test_timing_eval.py`
- Add/modify: focused `backend/tests/test_work_queue.py` if separation improves clarity.

- [x] Use the small two-person same-time encounter scenario to compare exact per-person request digests, decisions, event ordering and RNG between scan and incremental modes.
- [x] Cover schedule, cancel/reschedule, activity finish, interruption, family travel or visit, urgent need, relevant danger observation, passive motion observation and task completion across the evaluator and focused domain tests.
- [x] Assert one request per due person, coalesced reasons remain present, and one person's observations never appear in another person's packet. The index deduplicates by person; request digests and observation-isolation tests cover the resulting packets.
- [x] Checkpoint and reconstruct the index at a boundary, then compare the resumed scripted run's decisions, events, outcomes and RNG state with the uninterrupted scan run. The reconstruction test was proven to fail when candidate discovery was disabled.
- [x] Demonstrate test failures by removing one delta/update at a time and restoring it; do not add change-detector tests. Focused RED runs covered the missing schedule-change contract, full-population candidate discovery, an extra people scan, and disabled index reconstruction; each implementation was restored before GREEN verification.
- [x] Keep regular tests short and deterministic; no paid Jev calls or 30-minute population runs in pytest.

### Task 4: Compare scan and incremental index

**Files:**

- Modify: this plan with concise measurement findings.
- Modify: `.agents/plans/people-routines-history/roadmap.md` with the recommendation and next dependency.

- [x] Compare current scan and incremental-index modes on the same seed-61308, 100-person, 1,800-second event-driven scenario with identical scripted choices; run at least three unprofiled repeats per mode.
- [x] Record candidate people presented to targeted preparation, actual decision packets, index update time, due-item selection time, next-boundary discovery time, full-run wall time, boundary and event counts, queue size, memory/copy metrics and serialized bytes.
- [x] Run a separate scan-oracle parity pass; record mismatches and prove exact ordered decisions, request packets, events, outcomes and RNG state. Measure Jev-equivalent requests only; no provider calls.
- [x] Assess the scale check. The canonical scenario generator fixes the hotel population at 100; constructing a 500-person case would require changing or duplicating scenario rules, so no synthetic scale result is claimed.
- [x] Use cProfile only for hot-function ranking. Report unprofiled repeated wall time separately and include the queue update/maintenance cost rather than just candidate selection.
- [x] Apply the adoption gate. The candidate path preserves behavior but is 10.9% slower end to end and uses more traced memory, so keep the existing scan and reopen only if profiling a larger real scenario shows decision discovery has become a material runtime share.
- [x] Do not choose persistent database queue state, distributed workers or event sourcing in this prototype. No ADR is needed because the result is an evaluator-only implementation recommendation, not a durable production architecture change.

#### Execution findings

- The seed-61308 scenario has 100 people, 24 boundaries, 181 decision packets and 735 events. Three unprofiled repeats per mode produced median wall times of 1.038 seconds for scan and 1.151 seconds for incremental discovery (10.9% slower). The scan path does not collect boundary deltas; the incremental result includes index seeding, delta capture and index maintenance. A separate 1,800-second pair matched decisions, complete request digests, events, outcomes and RNG state exactly.
- The scan considered all 100 people at each boundary (2,400 person-boundary opportunities); the index presented 191 candidate IDs total (100 in the opening wave, with at most 100 in one boundary), yielding the same 181 packets. Median decision collection was 185.18 ms for scan and 180.07 ms for the index. Incremental costs were 2.89 ms to seed, 2.61 ms to select candidates and 33.43 ms to apply index updates. Median next-boundary discovery was 8.63 ms for scan and 8.77 ms for incremental.
- The index reached 246 pending items, with 51,714 serialized bytes (about 50.5 KiB). A separate traced-memory run peaked at 11,712,941 bytes for scan and 15,733,829 bytes for incremental (34.3% higher). Cumulative serialized checkpoint bytes were identical at 33,050,802, event bytes at 322,295, and owned-state full-world copy elisions at 214.
- cProfile was used only to rank functions. `evolve_moment_v13`, `resolve_decisions_v4`, `available_decisions_v13` and repeated `deepcopy` work dominate; next-boundary discovery and candidate selection are small. Profiled wall time is excluded from the comparison above.
- The generator cannot vary population without changing its canonical scenario rules, so a 500-person scaling claim is not made. Keep the current scan. Reopen only after a larger behaviorally valid scenario shows candidate preparation is a significant share of total runtime; measure inner readiness and next-boundary scans separately before choosing another queue design.

#### Post-merge ordinary-hotel checkpoint

- PR #36 merged at `e2e78b4` after fresh exact-head code and plan reviews. The review passed 60 focused tests and independently confirmed scan/index parity for 1,800 simulated seconds.
- The post-merge 100-person v13 run used seed 61308 and real OpenRouter Jev calls. It started at 18:00 and was stopped at elapsed second 340 after 88 committed moments, 231 choices, 643 events and about $0.0623 recorded choice usage. Seventy of 87 consecutive moment gaps were zero seconds.
- The run exposed a real same-time intention loop: receptionist Wendy alternated `change:help` and `resume_paused:abandon_active` 34 times each at t=340 because `help` had no feasible option in her packet. Housekeeping worker Kristopher completed the same 30-second first-aid check with no observed change five times after its first attempt, then attempted it again. These findings are recorded as the next bounded repair, stage 6c.8.
- Guests did use meal/drink offerings, downtime and purposeful waits. The 40 scheduled housekeeping tasks remained pending at elapsed second 340; their due time is 54,000 seconds (15 hours after the 18:00 start). This short live run does not establish cleaning behavior or a complete ordinary-routines checkpoint. Keep 6d pending and repeat the checkpoint after 6c.8.
- The stage 6c.8 real-Jev run (seed 61308, run `098ef930-3c60-4f71-b69c-8134f2785ebf`) predates its final fresh-review corrections. It reached elapsed second 735 with 39 committed moments, 227 decisions, 745 events and about $0.05354 recorded choice usage. It showed offering, downtime, wait, food and drink activity and no unavailable care options. Fourteen of 38 moment gaps were zero seconds. About 11 minutes wall time yielded 12 minutes 15 seconds of game time, so the planned 60-minute checkpoint was not achievable within its 30-minute cap at the measured pace. The bounded follow-up is stage 6c.9; do not claim the full ordinary-routines checkpoint or cleaning-window behavior from this sample.

### Task 5: Close out the prototype and keep the roadmap accurate

- [x] Update checkboxes and roadmap from measured evidence; leave raw run output out of Git.
- [x] Obtain fresh exact-head subagent code and plan reviews, address the requested fixes, merge PR #36 after approval and fast-forward `main`.
- [x] Run `git diff --check`; keep long measurements outside regular test execution.

## Acceptance

- The opt-in queue path chooses due people without running the all-person decision-discovery loop after initial seeding.
- Explicit boundary deltas cover every measured eligibility change; unexplained or missed wakeups fail the scan oracle.
- Queue and scan produce identical frozen request data, decisions, events, outcomes and RNG state in the bounded encounter and 30-minute calm-hotel evaluations; rebuilding the index from a mid-run checkpoint matches the uninterrupted scan run.
- Performance results include queue maintenance and show whether full-run gains justify the complexity; no live scheduler adoption is implied.
