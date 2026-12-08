# Incremental due-work scheduling evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure the live owned-state v13 scheduler and engine path, then decide from comparable evidence whether an incrementally maintained due-work queue is worth a production implementation.

**Architecture:** Extend the offline timing evaluator to select snapshot or owned state for repeated runs and profiling. Measure decision collection, next-boundary discovery, engine evolution and the existing snapshot-rebuilt queue diagnostic against the same deterministic 100-person scenario. Keep both schedulers evaluator-only; this stage does not select a production queue architecture or alter live decisions.

**Tech Stack:** Python 3.12, Django management command, pytest, existing v13 timing evaluator and cProfile; no Jev or database calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, sections `Simulation processing`, `Time and scheduled events`, and `Decision eligibility and activities`; ADR-0012; `.agents/plans/people-routines-history/roadmap.md` stage 6c.6.

**Execution Strategy:** `executing-plans` - the command mode, measurement fields, and comparison all share one evaluator interface and deterministic scenario. Inline sequential work lets the snapshot and owned measurements use the same path and reviewable outputs without handoff overhead.

## Global Constraints

- The live production path remains exclusively owned state in v13; snapshot mode exists only as a comparison baseline.
- Do not contact Jev, change provider concurrency, add Celery, a broker, durable queue state, or database-backed scheduler logic.
- The work queue remains diagnostic and must not drive or mutate the simulation run.
- Compare the same seed, scenario, horizon and scripted choices; ordered decisions, events, outcomes and RNG state must match where modes claim equivalence.
- Keep generated profiles and benchmark outputs outside Git, under `Z:\_agent-scratch\survival-simulator`.
- Keep the long population measurement out of pytest's regular path; unit tests use short horizons.
- A full-snapshot queue rebuild is not evidence of incremental speedup.
- Preserve deterministic same-time phases, source-specific decision reasons, ownership/fencing, replay and cancellation semantics as requirements for any later queue plan.

## Review Focus

- The CLI actually profiles and measures the requested ownership mode; cover in Task 1.
- Owned and snapshot runs preserve ordered behavior, while profiling and queue diagnostics do not affect the input or outcome; cover in Task 1 and Task 2.
- The queue diagnostic agrees with current decision readiness and the next scheduled boundary after the passive-observation fix; cover in Task 2.
- Performance conclusions separate unprofiled repeated wall time from cProfile ranking and diagnostic overhead; cover in Task 3.
- A production queue is deferred if due-work discovery is a minor share of cost or if parity cannot be established; cover in Task 4.

---

### Task 1: Expose owned-state timing and profile modes

**Files:**

- Modify: `backend/simulation/management/commands/evaluate_timing_models.py`
- Modify: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Consumes: `run_scenario(..., state_ownership='snapshot'|'owned')` and `profile_scenario(..., state_ownership=...)` already implemented in `simulation.timing_eval.runner`.
- Produces: `evaluate_timing_models --state-ownership snapshot|owned`, defaulting to `snapshot` to preserve existing evaluator behavior. Every `runs.jsonl` record and `profile.json` identifies the selected state-ownership mode.

- [x] Add a short management-command test that invokes a 20-second event-driven run with `--state-ownership owned` and reads `runs.jsonl`; assert the summary reports `state_ownership_mode: owned` and a positive full-world-copy-elision count.
- [x] Run the new test and confirm it fails because the command does not accept or forward `--state-ownership`.
- [x] Add the CLI argument with choices `snapshot` and `owned`, pass it to both `run_scenario` and `profile_scenario`, and include the chosen mode and full-world-copy-elision count in `_model_summary`.
- [x] Include the selected mode in `profile.json`; do not change existing default timing matrices or clock-model defaults.
- [x] Run the short management-command test and existing timing evaluator unit tests; verify snapshot mode remains the default and owned mode reports copy elisions.

### Task 2: Measure next-boundary discovery and queue diagnostic costs

**Files:**

- Modify: `backend/simulation/timing_eval/runner.py`
- Modify: `backend/simulation/management/commands/evaluate_timing_models.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Consumes: Task 1's explicit ownership selection and the existing `WorkQueue.from_snapshot` / `compare_queue_with_scan` diagnostic.
- Produces: each boundary's unprofiled `next_boundary_ms`, cumulative next-boundary time in the model summary, existing `decision_collection_ms`, `engine_evolve_ms`, and queue diagnostic totals. Timing instrumentation is evaluator-only.

- [x] Add a narrow timer around the engine's `v4.rules.next_boundary` call for event-driven passes. Do not time `WorkQueue`'s second scan as engine work; retain its existing separately reported comparison cost.
- [x] Record the per-boundary `next_boundary_ms` and total it in the run summary and `_model_summary`.
- [x] Extend the complete small-run diagnostic test to run the queue check in owned mode against the snapshot baseline and assert identical ordered decisions, events, outcomes and RNG state; assert zero readiness and scheduled-boundary mismatches after 6c.5.
- [x] Add or extend a short two-person encounter test to show queue diagnostics leave same-time arrival/turn event order unchanged.
- [x] Run `pytest -q tests/test_timing_eval.py` from `backend/` and `git diff --check`.

### Task 3: Run comparable post-ownership measurements

**Files:**

- Modify: `.agents/plans/people-routines-history/06c6-incremental-due-work-evaluation.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`

**Interfaces:**

- Consumes: Task 1's ownership selector and Task 2's decision, boundary, engine and queue timing metrics.
- Produces: off-repo measurements and a concise evidence-based recommendation in the roadmap, with no generated benchmark files committed.

- [x] Run three unprofiled, event-driven 100-person, seed-61308, 1,800-second scripted-policy repeats in both snapshot and owned modes. Use separate new output folders outside the repository.
- [x] Run one cProfile pass in each ownership mode; use it only to rank hot functions and call counts, never for wall-time comparisons.
- [x] Run one owned-mode `--compare-queue` pass on the same scenario. Report scan candidate count, queue candidate count, readiness mismatches, boundary mismatches, queue rebuild and diagnostic overhead, and zero-decision boundaries.
- [x] Compare medians for unprofiled wall time, decision collection, next-boundary discovery and engine evolution. Report the scheduler share of owned-mode wall time as `(decision collection + next-boundary discovery) / wall time`; report diagnostic rebuild time separately.
- [x] Treat the scan as non-material for this 100-person workload when decision collection plus next-boundary discovery is below 10% of median owned-mode wall time. If below that gate, recommend deferring a production queue and record what population or workload would justify reopening it. If at or above the gate, record the specific dominant scan and draft the next bounded prototype scope without changing the live worker in this plan.
- [x] State that scripted policies do not measure Jev network latency or decision quality and that the result is specific to this seed, horizon and population.

#### Measurement findings

The three unprofiled repeats produced a median wall time of **8.28 seconds in snapshot mode** and **0.97 seconds in owned mode** (8.6x faster). Each mode had 24 boundaries, 181 scripted choices and 735 events. A direct full-result comparison confirmed identical ordered decisions, events, final outcomes and RNG state.

Across owned repeats, median outer decision collection was **181 ms**, next-boundary discovery **6.4 ms**, and engine evolution **493 ms**. Using the plan's gate, the measured outer `prepare_decisions_v13` collection plus `next_boundary` discovery consumed **19.4%** of median owned run wall time. This crosses the 10% investigation threshold for further study; it does not account for scheduler/readiness scans nested inside engine evolution. The owned profile ranks `available_decisions_v13` and `prepare_decisions_v13` as discovery-related functions; next-boundary search itself is small. cProfile is used only to rank costs: the snapshot profile shows 24.3 million `deepcopy` calls (35.9 profiled seconds), while owned mode shows 973 thousand (1.39 profiled seconds).

The owned queue diagnostic matched scan readiness and scheduled boundaries at all 24 boundaries. The outer person scan considered all 100 people at each boundary (2,400 person-boundary checks); the rebuilt queue held 3,506 entries and produced 191 decision-candidate person checks across boundaries (181 choices; reasons can coalesce). Eight boundaries had no decisions. Rebuilding cost 33.9 ms and total diagnostic work 90.5 ms. Because this queue is reconstructed from snapshots, its timing is not evidence that an incrementally maintained queue will be faster. It is enough to justify a bounded evaluator-only incremental-queue prototype that measures update costs against the current person scan while retaining deterministic outcome parity; it does not justify changing the live worker or adopting a database/broker.

These are scripted choices, not Jev provider calls; they do not measure network latency or decision quality. Findings are specific to seed 61308, this 100-person scenario and a 1,800-second horizon. Raw output and profiles remain in `Z:\_agent-scratch\survival-simulator`.

### Task 4: Close out the evaluation and keep the roadmap truthful

**Files:**

- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: this plan

**Interfaces:**

- Consumes: Task 3's measured results and recommendation.
- Produces: stage 6c.6 status and the justified next stage, without claiming that a diagnostic rebuilt from the snapshot is incremental.

- [x] Record a pending evaluator-only incremental-queue prototype after this stage because the measured scan crossed the materiality threshold; retain decision, event, outcome and RNG parity as its contracts, and leave the live worker unchanged.
- [x] Mark 6c.6 complete after this PR merges.
- [x] Obtain the required fresh exact-head subagent review, address findings and merge only on an explicit approval. Fast-forward `main` after merge.
- [x] Run `git diff --check`; leave the long 100-person evaluator and any other extended run outside the regular test path.

## Acceptance

- The evaluator can repeat and profile the current owned-state path without changing production scheduling.
- The snapshot baseline and owned mode produce exact ordered decisions, events, outcomes and RNG state for the measured scenario.
- The scan-versus-queue diagnostic measures its own rebuild cost and agrees with the current scheduler after the 6c.5 observation fix.
- The reviewable result says whether due-work discovery is material for this workload and either justifies a concrete incremental prototype or defers it.
- No persistent queue, Celery/broker, database migration or live worker behavior changes in this stage.

