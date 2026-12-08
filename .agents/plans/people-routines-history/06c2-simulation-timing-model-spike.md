# 6c.2 Simulation Timing Model Spike Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Keep the long evaluation out of the regular test path.

**Goal:** Measure the current event-driven clock and its all-person scheduling work against fixed-step and hybrid prototypes on identical scripted hotel scenarios. Profile work discovery separately and recommend processing and time-advance evaluations independently from measured behavior.

**Architecture:** Keep snapshot v13 and production worker decision/clock behavior unchanged. Add an isolated evaluation harness that restores the same saved state and scripted decision policy. Compare time advancement (event-driven, fixed 1/5/10 second and hybrid); profile the existing all-person decision/deadline scans separately from a future deduplicated queue prototype. Collect elapsed wall time, boundaries/passes, decisions, ordering, activity outcomes and serialized checkpoint/event payload sizes. A work queue treats a tick as a unit of processing, not as one second; multiple passes may resolve at the same simulated second. Bounded worker timing logs are diagnostic only and do not change decision behavior.

**Tech Stack:** Existing Python simulation domain, Django management command, pytest and current v13 scenario generation. The offline clock evaluator makes no Jev calls; a separate live-worker diagnostic run uses the configured Jev client. No new dependencies.

**Spec:** `.agents/specs/event-driven-simulation.md`, especially “Boundary ordering and conflicts” and “Future clock-model spike”.

**Execution Strategy:** `executing-plans` (sequential experiment; keep prototype and fixtures within the main checkout).

## Global Constraints

- Current simulation snapshot and person-state contract remain version 13.
- Production clock semantics, worker decisions and Jev call behavior remain unchanged by the prototype.
- All models start from the same immutable v13 snapshot, seed and scripted decision policy; copy and replay must not call Jev.
- Capture every committed evaluation boundary's simulated interval, event/observation counts, decision count grouped by reason and real processing duration. Summarize zero-, one- and longer-than-one-second gaps over successive simulation-time windows to test whether event-driven processing already behaves like a dense tick after the initial 100-person decision wave.
- Keep passive observations and their attention-resolved observers distinct from decisions due at the boundary. Report scripted decision requests per boundary so an engine tick with zero Jev-equivalent choices remains visible.
- Treat parallelism as a separate execution dimension: measure decision/context collection, scripted response selection and engine advancement independently; identify safely concurrent per-person work versus shared state that still requires deterministic ordered resolution. Do not implement parallel mutation or infer real provider latency from the scripted policy.
- Diagnose the live worker critical path separately from the offline clock benchmark. Existing `Moment.created_at` to `committed_at` duration is only a whole-boundary measure; capture phase and per-call latency for choice requests, relationship-weight updates, lease/database writes, provisional engine resolution and commit. Include request count, configured/in-flight concurrency and wave count. Keep this instrumentation bounded and tied to a real Jev run when credentials and service are available.
- Assess a queued worker such as Celery only against those measurements. The current worker already overlaps up to eight provider calls in-process, so queueing alone is not an assumed speedup. Measure whether more bounded concurrent I/O or additional worker processes shorten the Jev wait, while preserving one frozen decision boundary and the existing wait-before-apply barrier. Include broker/dispatch and result-persistence overhead, provider limits, duplicate delivery/idempotency and the serial relationship-update phase.
- Simulated seconds remain authoritative. The fixed-step prototypes must report event quantization and simultaneous-event ordering explicitly.
- Clock policy and work scheduling are independent comparison axes: a work queue may run with event-driven or fixed-step time, and a fixed step does not itself remove all-person scans or unnecessary wakeups.
- Any future work-queue prototype must deduplicate pending work by person while retaining all meaningful reasons, enqueue only affected observers/actors after the boundary's observation phase, and remain recoverable/replayable. It must preserve deterministic phase and same-time ordering, activity cancellation/rescheduling, the frozen Jev batch and apply-after-all-answers barrier. Provider latency must never advance simulated time.
- The default calm-hotel comparison uses 100 generated people, one repeat and a bounded 30-minute horizon. A two-hour run is opt-in because the current engine's cost grows sharply with elapsed state/history and one-second stepping is expensive. The encounter comparison is a separate small fixture with tightly spaced movement and threat events.
- Store generated benchmark output outside Git. Report payload-byte estimates as serialized state/event bytes, not measured MySQL disk usage.
- Mark any long multi-scenario evaluation with pytest `integration`; backend defaults exclude that marker.
- Do not select or implement a new production tick duration from one run. A clock-model decision requires a reviewed finding and, if accepted, an ADR and a separate production implementation plan.

## Review Focus

- Reproducibility: same starting state, scripted choices, stable event ordering and repeatable results.
- Decision semantics and batching: gather all due person-specific requests against one frozen boundary state; clock ticks must not create decisions by themselves. Compare work per boundary and the number of concurrent choices with the gap distribution.
- Attention: report motion observations, passive notices and observation-caused decision wakeups separately.
- Work discovery: profile the current all-person decision and deadline scans and separate their cost from state copying/engine advancement. Count due decisions and empty passes; verify that passive observation does not enqueue a decision by itself. Use the result to scope a dedicated queue prototype rather than assume queue overhead is free.
- Execution strategy: assess whether phase cost suggests parallel decision preparation/provider requests or engine proposal calculation, and where central conflict resolution remains necessary. Do not compare clock models with different parallelization.
- Timing fidelity: record event lateness, rounding and changed order for 1-, 5- and 10-second steps.
- Behavior: compare task completion, need changes, movement, interruptions and encounter outcomes, not runtime alone.
- Storage: distinguish event/checkpoint serialization growth from database storage overhead.

---

### Task 1: Build a reproducible evaluation runner

**Status:** complete.

**Files:**

- Create: `backend/simulation/timing_eval/__init__.py`
- Create: `backend/simulation/timing_eval/runner.py`
- Create: `backend/simulation/timing_eval/scenarios.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- `run_scenario(initial_state, clock_model, step_seconds, decision_policy, horizon_seconds)` returns a result containing model settings, simulated end time, boundary count, decision count, ordered events, activity/task outcomes, wall duration and serialized snapshot/event byte totals.
- The scenario builder returns a fresh deep copy of a seeded v13 snapshot for every trial.
- The script policy selects only offered option IDs using fixed, documented per-person rules and records its selections; it never contacts Jev.

- [x] Write tests that prove repeated event-driven trials with the same snapshot and policy produce identical event and outcome records.
- [x] Verify the scenario fixture has 100 people, one initial infection and a two-hour bounded horizon.
- [x] Implement the event-driven baseline by advancing to the next meaningful event/activity/need boundary through the current v13/v4 engine seams.
- [x] Record boundaries, policy decisions, outcomes and compact serialized payload byte estimates without writing benchmark output into the repository.
- [x] Run `pytest -q tests/test_timing_eval.py` and confirm all focused tests pass.

### Task 2: Add fixed-step and hybrid evaluation prototypes

**Files:**

- Modify: `backend/simulation/timing_eval/runner.py`
- Modify: `backend/simulation/timing_eval/scenarios.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Fixed-step mode advances no more than the configured step before resolving due movement, needs, activities and decisions; it records scheduled-event lateness and preserves the engine’s stable within-boundary ordering.
- Hybrid mode uses event-driven advancement in the calm scenario and switches to a configured short step only while the encounter fixture is active.

- [x] Add a test that 1-second fixed steps preserve event order and outcomes of the event-driven baseline in a deterministic fixture.
- [x] Add parameterized 5- and 10-second cases that assert recorded event lateness is bounded by the step and report any changed ordering instead of asserting equivalence.
- [x] Add a simultaneous-action encounter fixture with movement completion, threat escalation and a second person’s response close enough together to expose ordering or rounding differences.
- [x] Compare event-driven, fixed-step 1/5/10 and hybrid modes from identical cloned starts; assert clock ticks alone create no decision requests.
- [x] Run `pytest -q tests/test_timing_eval.py` and confirm all focused tests pass.

### Task 3: Measure runtime, state growth and behavior on the bounded hotel

**Files:**

- Create: `backend/simulation/management/commands/evaluate_timing_models.py`
- Create: `backend/tests/test_timing_eval_integration.py`
- Modify: `backend/simulation/worker.py`, `backend/config/settings.py` and `backend/tests/test_worker.py` for bounded structured worker phase timings.
- Modify: `backend/pytest.ini` only if the existing `integration` marker is not sufficient.

- [x] Add an opt-in command for repeated runs of all clock models, with seed, horizon and output directory arguments; default output is a new directory outside Git.
- [x] Compare event-driven, fixed 5- and 10-second, and 1-second hybrid once each on an identical 100-person, 30-minute calm-hotel setup. Capture wall time, boundary gap distributions (including zero/one-second gaps), decision counts per boundary, event/observation counts, motion attention versus observation wakeups, ordered event digest, activity/task outcomes and serialized state/event bytes. The one-second fixed-step pilot was stopped after 15 minutes without a completed result; record that cost limit rather than extrapolating a clock result from it.
- [x] Run the focused encounter fixture at 1-, 5- and 10-second granularity and record event lateness, changed order, movement/attack/interruption outcomes and any tie-breaking differences.
- [x] Measure the live worker's current boundary critical path independently of the scripted clock benchmark: attribute time to choice-provider waves, relationship-weight-provider waves, lease renewal and result persistence, provisional resolution and commit. Record request latencies, request count, concurrency/waves, retries, and total boundary time for a representative real Jev run.
- [x] Profile the current all-person scheduler and engine call tree separately. Compare scan/context cost with evolution, state-copy and event-advancement cost, and use the profile to scope rather than assume a future queue optimization.
- [x] Use those phase measurements to decide whether Celery or another bounded concurrent I/O executor would improve one run's completion time, or only improve throughput across independent runs. Do not introduce Celery unless the measurements show useful work beyond the current eight in-process concurrent requests and the gain justifies broker, worker and idempotency costs. A concurrency-16 trial shortened the same-size initial wave, but one paired sample is insufficient to justify Celery; keep the current local executor and evaluate more concurrency before adding a broker.
- [x] Add an opt-in two-hour event-driven evaluation test marked `integration`; verify the default `pytest` path does not collect it, and document the explicit integration command. Keep fixed-clock experiments opt-in and bounded.
- [x] Summarize whether the event-driven clock already has tick-like boundary density after the initial decision wave, and compare that boundary work with fixed 5/10-second and hybrid processing. Use phase timings to identify which work can run concurrently and which shared outcomes require deterministic resolution; do not implement parallel state mutation or attribute scripted time to provider latency. Recommend whether to retain event-driven time, prototype a hybrid further, or investigate a fixed step; keep the result seed- and horizon-specific and do not choose an architecture from one run alone.

### Task 4: Close the spike without changing production timing

**Files:**

- Modify: `.agents/plans/people-routines-history/06c2-simulation-timing-model-spike.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/specs/event-driven-simulation.md` to preserve the processing-pass/work-queue distinction and separate it from clock choice.
- Add or amend an ADR only if the user accepts a durable clock-ownership change.

- [x] Update task checkboxes and record the recommendation and material measurement limits in the spike plan.
- [x] Keep stage 6c’s calm-hotel checkpoint open because the timing fixture does not establish a sustained normal-operation checkpoint; keep stage 6d gated behind 6c.3.
- [x] Leave production clock/decision behavior unchanged in this spike; route any selected production change into its own ADR-backed plan.
- [x] Run `git diff --check`, receive a fresh exact-head subagent review, and merge only after focused validation and review are green (PR #30 merged as `dd57991`).

## Findings so far

On the 100-person, seed-61308, 30-minute calm-hotel case, event-driven processing completed 24 boundaries in 8.48 seconds. It emitted 735 events and 181 scripted choices; 8 boundaries had no decisions. The 24 gaps included 3 zero-second gaps, no one-second gaps and 21 longer gaps (median 20 simulated seconds, maximum 560). Motion observation produced 137 observations but only one decision wakeup. The measured time inside engine evolution was 7.97 of 8.17 seconds; decision collection was 0.19 seconds and scripted option selection was negligible. A profiler run of this case attributed most engine time to nested `deepcopy`: `evolve_moment_v13` called 24 times, `advance_v4` 24 times, and `start_leg` 75 times (about 6.6 cumulative profiled seconds). Scheduler/context preparation was under one profiled second, versus about 36 profiled seconds cumulative in `deepcopy`; profiler timings are inflated by instrumentation and are useful for ranking, not wall-time estimates. This makes state-copy cost the first engine optimization candidate; a scheduler-only work queue may save little unless it also avoids processing or copying unaffected state.

For the same seed, horizon and policy, fixed 5-second stepping took 153.30 seconds and 369 boundaries; fixed 10-second stepping took 79.41 seconds and 189 boundaries. Both produced different event order and outcomes from event-driven processing. The 10-second case reported up to 5 seconds of scheduled-event lateness. The 1-second fixed-step 30-minute pilot had no completed result after 15 minutes and was stopped. Hybrid 1-second in the calm case followed the event-driven path: 24 boundaries, 8.54 seconds, with the same event digest and outcomes. In the tight encounter, fixed 1- and 5-second and hybrid 1/5/10-second results retained the event-driven order; fixed 10-second stepping changed it. These single-seed measurements reject naive fixed-second stepping as a practical default but do not determine a production clock.

The live Jev boundary timing is a separate execution path. At concurrency 8, a fresh initial wave completed 100 choices and 57 relationship updates in 26.23 seconds: 13 choice waves and 8 relationship waves, with no choice retries. At concurrency 16, a second fresh wave completed 100 choices and 60 relationship updates in 19.37 seconds: 7 and 4 waves. That pair suggests bounded provider concurrency can shorten a large boundary, but differing seeds and one trial each do not establish a general optimum. The existing in-process executor already supplies concurrency, so Celery is not justified for one-run latency yet; consider it later for horizontal scaling or throughput across independent runs only if provider limits and result-write costs permit it.

The next evaluation should separate clock policy from engine work scheduling. The current all-person scans are measurable candidates, but profiling shows full-state copies and advancement dominate this bounded event-driven case. A follow-on should compare a deduplicated local work queue and state-delta/copy strategy against the current scan-and-copy path, with meaningful observations coalesced per person, multiple work passes allowed at one simulated second, and unchanged replay and same-time ordering. This is an exploratory follow-on, not an accepted architecture or an ADR decision. An attempted default three-repeat, two-hour matrix was stopped after 30 minutes without a completed first result, so the command now defaults to one 30-minute repeat.
