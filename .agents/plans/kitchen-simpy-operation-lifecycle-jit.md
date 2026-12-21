# Kitchen SimPy Operation Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement the accepted tasks in order.

**Goal:** Move the kitchen preparation process lifecycle and retained-runtime reconciliation from the engine coordinator into the existing `world.kitchen` domain while preserving all observable behavior.

**Architecture:** `world.engine` continues to create and own one SimPy environment per Run, advance the shared boundary stream, and call kitchen operations at the same phase positions. A kitchen-owned runtime operation receives that shared environment and explicit references to its kitchen projection state; it does not create an environment, worker, clock, event bus, or durable authority. SQL persistence, task assignment, slot ownership, causal events, command fencing, and post-commit orchestration remain in their current owners.

**Tech Stack:** Python, Django, SimPy 4.1.2, Django `SimpleTestCase` and database `TestCase`.

**Spec:** [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md), [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md), [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md), the current [SimPy runtime capability plan](simpy-domain-operation-runtime-delivery-design.md), and source at exact base `c1874560f9eb152f689c9e206804c68f3bedb93b`.

**Execution Strategy:** `executing-plans` - the test move, operation extraction and integration validation are sequential and share one phase-order context; a fresh executor/reviewer boundary per task would add handoff cost without making these dependent edits independently rejectable.

## Global Constraints

- Keep `EngineRuntime` and the single `simpy.Environment` Run-owned in `world.engine` and `world.runtime`.
- Keep MySQL authoritative for requests, preparation attempts, slots, task ownership, due times, outcomes, events and causal order.
- Preserve accepted D1 ownership and ADR-0056 cooking behavior: absolute due time through hide/release/takeover, burn if no cook attends, same request remains retryable, and physical arrival settles before a preparation finish at the same second.
- Preserve warm-runtime and SQL-rebuild semantic equivalence, the existing post-commit projection and invalidation fallback, and the `EngineRuntime.deliver_committed_meal_preparations` compatibility/patch target.
- Do not change `world/services.py`, `world/test_services.py`, `world/housekeeping/**`, `world/runs/**`, schema, API, defaults, decision eligibility, or product behavior.
- Do not claim that pure in-memory engine tests establish SQL transactions, worker fencing, or production concurrent-writer serialization.
- No simulation Run or provider/model request.

## Review Focus

- At an exact preparation deadline shared with a cook's physical arrival, movement and service-stage arrival must settle before the preparation. Cover with `world.kitchen.tests.test_runtime_lifecycle.KitchenPreparationRuntimeTests.test_same_second_kitchen_arrival_precedes_prep_finish`.
- A running timer uses its persisted absolute due time after reconstruction; paused preparations with null `due_at` retain remaining duration without entering the running timer queue. Cover in the moved pure engine tests and the retained database reconstruction test.
- A released/taken-over attempt keeps its original due time and a burn/retry keeps the same request while creating a distinct preparation attempt. Cover with the named unchanged `MealServicePersistenceTests` cases below.
- Committed preparation delivery is applied after SQL commit, idempotent for the same projection and fails closed on conflicting/uncertain facts. Cover with the retained warm-versus-rebuilt service test; keep `RunRuntime` invalidation/rebuild as fallback.
- Cook task completion/event causality and ready/burn ordering remain unchanged when the engine delegates operation mechanics to the kitchen module. Cover with the existing SQL-backed service path.

---

## Source and ownership map

Exact source base is `c1874560f9eb152f689c9e206804c68f3bedb93b`.

- `world.engine._engine_boundary_stream` creates the Run's SimPy environment and shared state. Its kitchen-specific lifecycle currently spans the `work(activity)` cook-task branch around lines 925-958, initial preparation timer registration around 1132-1148, elapsed-time updates around 1454-1456, due preparation settlement around 1185-1234, and settlement calls at the initial boundary and next-time finish phase around 1258 and 1701. These calls order kitchen completion relative to movement arrivals, exposure capture, other SimPy callbacks, and shared phase work.
- `EngineRuntime.deliver_committed_meal_preparations` around line 1763 takes the existing advance lock and reconciles a committed kitchen projection into the paused stream. Preserve the method name and its closed/concurrent/runtime-state error contracts; `RunRuntime` and service tests use its public engine method as the delivery seam.
- `world.kitchen.preparations` owns durable accepted work assignment, outcome persistence, slot release/refill, cook-task/activity completion, and causal SQL events. `world.kitchen.runtime_projection` owns the immutable SQL facts. `world.runtime.advance_delivery` owns the post-commit orchestration and invalidation fallback. Do not move those transaction or Run-ownership responsibilities.
- Existing pure in-memory cases in `ReconstructedSimPyTests` are `test_paused_and_preparing_orders_advance_without_comparing_null_due_times`, `test_each_meal_order_finishes_on_its_own_prep_timer`, `test_same_second_kitchen_arrival_precedes_prep_finish`, and `test_accepted_cook_starts_takeover_of_unassigned_running_preparation`. Their bodies and assertions move unchanged into `world/kitchen/tests/test_runtime_lifecycle.py`; no assertion is removed or weakened.
- Existing database service tests remain in `world/test_services.py`, which this assignment does not edit. Their exact evidence scope is listed in acceptance below.

## Tasks

### Task 1: Place pure kitchen runtime behavior tests with the kitchen owner

**Files:**
- Create: `world/kitchen/tests/__init__.py`
- Create: `world/kitchen/tests/test_runtime_lifecycle.py`
- Modify: `world/test_engine.py`

**Interfaces:** The tests continue to call the public one-shot `advance_to_next_boundary` wrapper and assert observable state/events. They do not call a new module helper or assert import/file layout.

- [ ] Copy the four source-mapped kitchen preparation cases into `KitchenPreparationRuntimeTests(SimpleTestCase)` in the package-owned test module, keeping each test body and assertion unchanged except for the required import path and formatting.
- [ ] Run `python tools/run.py worktree-python -- manage.py test world.kitchen.tests.test_runtime_lifecycle world.test_engine --parallel 1` while the originals remain. Confirm the new package is discovered by Django and both locations pass.
- [ ] Remove the four moved method definitions from `world/test_engine.py`. No other test or assertion in the engine suite changes.
- [ ] Run `python tools/run.py worktree-python -- manage.py test world.kitchen.tests.test_runtime_lifecycle world.test_engine --parallel 1`; verify the moved tests occur once in discovery and retain the same pass/fail behavior.

### Task 2: Extract the kitchen-owned SimPy preparation lifecycle

**Files:**
- Create: `world/kitchen/operation_runtime.py`
- Modify: `world/engine.py`
- Test: `world/kitchen/tests/test_runtime_lifecycle.py`

**Interface:** Add a `KitchenPreparationRuntime` operation object in `world/kitchen.operation_runtime` that receives the environment created by `world.engine`, the current internal engine state/projection references, person/task/activity maps, meal-request and preparation collections, meal-ready events, and scheduled preparation IDs. It exposes narrowly named operations for accepted cook-task service entry, active preparation timer registration, elapsed-time projection, due-preparation settlement, and committed-projection reconciliation. It never creates or advances a second environment, persists SQL, chooses a person action, or owns a Run/worker/fence.

- [ ] Move the exact cook-task service-entry predicate/event payload, active preparation timeout registration and due-preparation attendance/ready-or-burn transition into the kitchen operation object. Preserve each condition, event dictionary, sort key and mutation sequence.
- [ ] Delegate the existing engine call sites to the operation object without changing their location or surrounding phase order. Keep movement arrival stepping and exposure finalization before kitchen settlement at both boundary locations; keep the subsequent same-time event loop step after kitchen settlement.
- [ ] Delegate preparation remaining-time projection through the operation object at the same elapsed-time point. Paused rows with null due time remain paused and are not scheduled as running timers.
- [ ] Move the body of committed projection reconciliation to the kitchen operation object. Keep `EngineRuntime.deliver_committed_meal_preparations` as the public compatibility method and retain closed-state checks, nonblocking advance lock, error release, delivery dedupe identity, conflict checks, and release of the lock in `finally` at the engine boundary.
- [ ] Keep the engine-owned `environment`, `_stream`, state copy and observation/phase coordination in `EngineRuntime`. The operation object retains only references to that one environment and its own passed kitchen collections.
- [ ] Run `python tools/run.py worktree-python -- manage.py test world.kitchen.tests.test_runtime_lifecycle --parallel 1`. Demonstrate intended-failure sensitivity by temporarily moving settlement before the same-time movement/arrival step; `test_same_second_kitchen_arrival_precedes_prep_finish` must fail because it observes burn/absence of ready, then restore phase order and rerun the test.

### Task 3: Validate persisted lifecycle and exact boundary behavior

**Files:** No additional production or test files. Validate only.

- [ ] Run `python tools/run.py worktree-python -- manage.py test world.kitchen.tests.test_runtime_lifecycle world.test_engine --parallel 1`.
- [ ] Run `python tools/run.py worktree-python -- manage.py test world.test_services.MealServicePersistenceTests --parallel 1`. This verifies the actual `advance_run`/SQL path including assignment rollback/retry, refill and warm-versus-rebuilt outcomes, persistent preparation reconstruction, released/taken-over work and original deadlines, unattended burn and same-request retry, active-pointer constraints, and one-time task completion/causal event.
- [ ] Review the final diff against ADR-0053, ADR-0056 and ADR-0058. Confirm no change in phase position, event payload/order, causal sequence, SQL boundary, projection delivery, D1 choice path, timer deadline, attempt identity, or invalidation policy.
- [ ] Run applicable focused checks and `git diff --check`; get a fresh independent exact-final-diff review. Fix findings and repeat affected validation/review.
- [ ] Record exact owner commit/base, test labels/results, mutation/restoration result and helper cleanup on the owner card. Hand the clean commit to the manager for rolling accumulation; do not open a per-batch PR.

## Acceptance and evidence limits

- The four pure engine cases move intact into the kitchen-owned package: null due-time handling for paused versus running work; independent per-order timers; same-second kitchen arrival before preparation finish; and accepted-cook start of an unassigned running preparation without due-time reset. Their removal from `world/test_engine.py` is a path move only, not a lost assertion or behavior.
- The unchanged SQL-backed service path to validate is:
  - `world.test_services.MealServicePersistenceTests.test_meal_assignment_failure_rolls_back_advance_and_can_retry_once` for transactional rollback and retry.
  - `test_completed_preparation_refill_matches_rebuilt_runtime_outcome` for actual `advance_run`, committed slot refill, duplicate projection handling, warm/rebuilt semantic parity, conflicting projection invalidation, and post-commit delivery failure/rebuild.
  - `test_preparing_meal_survives_database_boundary_reconstruction` for persistent request/preparation/slot state after runtime reconstruction.
  - `test_released_running_meal_keeps_deadline_and_reports_live_owner_during_takeover` and `test_rostered_post_shift_cook_accepts_d1_takeover_without_resetting_deadline` for release, successor ownership, original due time and persisted slot handoff.
  - `test_unattended_timer_burn_persists_and_reopens_the_same_order` and `test_failed_meal_attempt_can_retry_but_null_active_pointer_is_rejected` for one persisted burn, same request reopening, a distinct retry attempt and database constraint.
  - `test_timed_kitchen_work_completes_once_and_records_its_decision_cause` for durable task/activity completion and causal attribution.
- Keep the pure in-memory coverage distinct from those database contracts. None of these tests demonstrates simultaneous production writer serialization; no concurrency claim is added.
- The selected same-time edge is the accepted ADR-0056 physical cook arrival at exactly the original preparation finish: arrival and service-stage transition settle first, then the preparation outcome. D1 response timing is not changed.
- The extraction introduces no new domain rule, run setting, row, event, schema/API surface, provider call or runtime delivery policy. Existing module/method compatibility remains stable.

## Stop conditions

- Stop before a source edit if preserving the actual observed event phase order, absolute due time, single fenced Run owner or SQL rebuild behavior requires a new product decision or an edit to an excluded path.
- Stop if the existing service-path tests fail on the exact base for a pre-existing defect and cannot serve as validation evidence without changing excluded `world/services.py` or `world/test_services.py`; report the exact test and failure instead of broadening scope.
- Stop and report if moving the four tests cannot be discovered under the normal Django test runner.
- Do not change established kitchen semantics or remove invalidation/reconstruction.

## Completed Artifact Custody

This child JIT is the live implementation plan for this batch. Keep it with the completing source/test change. Do not delete or retire the current runtime capability plan, kitchen delivery plan, ADRs or separate housekeeping lifecycle/rollover plan in this batch. No manager-owned parent plan or cross-session map is edited here. A later successor may retire only after refreshed main contains both the promoted contract and implementation, complete scope and inbound-link review, and any index/link cleanup.
