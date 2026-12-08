# 6c.2 Simulation Timing Model Spike Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Keep the long evaluation out of the regular test path.

**Goal:** Measure the current event-driven clock against fixed-step and hybrid prototypes on identical scripted hotel scenarios, then recommend the next clock architecture from measured behavior.

**Architecture:** Keep snapshot v13 and the production worker clock unchanged. Add an isolated evaluation harness that restores the same saved state and scripted decision policy for each clock model, collecting elapsed wall time, boundary and decision counts, event ordering, activity outcomes, and serialized checkpoint/event payload sizes. Compare 1-, 5-, and 10-second fixed steps plus a hybrid prototype that advances ordinary time event-by-event and uses short steps only during a bounded encounter.

**Tech Stack:** Existing Python simulation domain, Django management command, pytest and current v13 scenario generation. No new dependencies or Jev provider calls.

**Spec:** `.agents/specs/event-driven-simulation.md`, especially “Boundary ordering and conflicts” and “Future clock-model spike”.

**Execution Strategy:** `executing-plans` (sequential experiment; keep prototype and fixtures within the main checkout).

## Global Constraints

- Current simulation snapshot and person-state contract remain version 13.
- Production clock semantics, worker decisions and Jev call behavior remain unchanged by the prototype.
- All models start from the same immutable v13 snapshot, seed and scripted decision policy; copy and replay must not call Jev.
- Simulated seconds remain authoritative. The fixed-step prototypes must report event quantization and simultaneous-event ordering explicitly.
- The main calm-hotel comparison uses 100 generated people and a bounded two-hour horizon. The encounter comparison is a separate small fixture with tightly spaced movement and threat events.
- Store generated benchmark output outside Git. Report payload-byte estimates as serialized state/event bytes, not measured MySQL disk usage.
- Mark any long multi-scenario evaluation with pytest `integration`; backend defaults exclude that marker.
- Do not select or implement a new production tick duration from one run. A clock-model decision requires a reviewed finding and, if accepted, an ADR and a separate production implementation plan.

## Review Focus

- Reproducibility: same starting state, scripted choices, stable event ordering and repeatable results.
- Decision semantics: clock ticks must not create Jev decisions by themselves.
- Timing fidelity: record event lateness, rounding and changed order for 1-, 5- and 10-second steps.
- Behavior: compare task completion, need changes, movement, interruptions and encounter outcomes, not runtime alone.
- Storage: distinguish event/checkpoint serialization growth from database storage overhead.

---

### Task 1: Build a reproducible evaluation runner

**Status:** in progress.

**Files:**

- Create: `backend/simulation/timing_eval/__init__.py`
- Create: `backend/simulation/timing_eval/runner.py`
- Create: `backend/simulation/timing_eval/scenarios.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- `run_scenario(initial_state, clock_model, step_seconds, decision_policy, horizon_seconds)` returns a result containing model settings, simulated end time, boundary count, decision count, ordered events, activity/task outcomes, wall duration and serialized snapshot/event byte totals.
- The scenario builder returns a fresh deep copy of a seeded v13 snapshot for every trial.
- The script policy selects only offered option IDs using fixed, documented per-person rules and records its selections; it never contacts Jev.

- [ ] Write tests that prove repeated event-driven trials with the same snapshot and policy produce identical event and outcome records.
- [ ] Verify the scenario fixture has 100 people, one initial infection and a two-hour bounded horizon.
- [ ] Implement the event-driven baseline by advancing to the next meaningful event/activity/need boundary through the current v13/v4 engine seams.
- [ ] Record boundaries, policy decisions, outcomes and compact serialized payload byte estimates without writing benchmark output into the repository.
- [ ] Run `pytest -q tests/test_timing_eval.py` and confirm all focused tests pass.

### Task 2: Add fixed-step and hybrid evaluation prototypes

**Files:**

- Modify: `backend/simulation/timing_eval/runner.py`
- Modify: `backend/simulation/timing_eval/scenarios.py`
- Test: `backend/tests/test_timing_eval.py`

**Interfaces:**

- Fixed-step mode advances no more than the configured step before resolving due movement, needs, activities and decisions; it records scheduled-event lateness and preserves the engine’s stable within-boundary ordering.
- Hybrid mode uses event-driven advancement in the calm scenario and switches to a configured short step only while the encounter fixture is active.

- [ ] Add a test that 1-second fixed steps preserve event order and outcomes of the event-driven baseline in a deterministic fixture.
- [ ] Add parameterized 5- and 10-second cases that assert recorded event lateness is bounded by the step and report any changed ordering instead of asserting equivalence.
- [ ] Add a simultaneous-action encounter fixture with movement completion, threat escalation and a second person’s response close enough together to expose ordering or rounding differences.
- [ ] Compare event-driven, fixed-step 1/5/10 and hybrid modes from identical cloned starts; assert clock ticks alone create no decision requests.
- [ ] Run `pytest -q tests/test_timing_eval.py` and confirm all focused tests pass.

### Task 3: Measure runtime, state growth and behavior on the bounded hotel

**Files:**

- Create: `backend/simulation/management/commands/evaluate_timing_models.py`
- Create: `backend/tests/test_timing_eval_integration.py`
- Modify: `backend/pytest.ini` only if the existing `integration` marker is not sufficient.

- [ ] Add an opt-in command for repeated runs of all clock models, with seed, horizon and output directory arguments; default output is a new directory outside Git.
- [ ] Run 3 repeats per clock model on the same 100-person, two-hour calm-hotel setup and capture wall time, boundary count, Jev-equivalent scripted choice count, ordered event digest, activity/task outcomes and serialized state/event bytes.
- [ ] Run the focused encounter fixture at 1-, 5- and 10-second granularity and record event lateness, changed order, movement/attack/interruption outcomes and any tie-breaking differences.
- [ ] Add an opt-in long evaluation test marked `integration`; verify the default `pytest` path does not collect it, and document the explicit integration command.
- [ ] Summarize the observed trade-offs and recommend whether to retain event-driven time, prototype a hybrid further, or investigate a fixed step. Keep the result seed- and horizon-specific.

### Task 4: Close the spike without changing production timing

**Files:**

- Modify: `.agents/plans/people-routines-history/06c2-simulation-timing-model-spike.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/specs/event-driven-simulation.md` only if the findings sharpen an accepted rule or a future evaluation boundary.
- Add or amend an ADR only if the user accepts a durable clock-ownership change.

- [ ] Update task checkboxes and record the recommendation and material measurement limits in the spike plan.
- [ ] Keep stage 6c’s calm-hotel checkpoint open unless independent run evidence satisfies its criteria; keep stage 6d gated if 6c remains incomplete.
- [ ] Leave production clock/decision code untouched in this spike; route any selected production change into its own ADR-backed plan.
- [ ] Run `git diff --check`, receive a fresh exact-head subagent review, and merge only after focused validation and review are green.
