# JIT: Assign pending meal orders when a cook task starts

- Status: plan-only, refreshed onto exact current `main@6cb9da653e82504227cb91a3e1c3c55a845a5fa3` after Stage3 03d merged in PR #194. Read-only comparison of `b735a452..6cb9da65` confirms the merged Stage3 additions: `world/services.py` adds notice-belief projection helpers and packet input in `freeze_decisions`, plus typed notice Evidence predicate use in `advance_run`; it does not change meal-order persistence, `PREPARATION_STARTED` handling, `_apply_meal_preparation_started`, or `_assign_meal_preparations`. No changes landed in `world/engine.py` or `world/test_services.py`. Added tests cover notice projection/privacy/paging, saved-packet compatibility and option isolation; none duplicates the planned new-cook `advance_run` assignment case. This is a read-only source/test comparison at exact main, not implementation authorization. A separate implementation assignment is required. Before any later source work, verify this exact main is still current, inspect all newer meal-service changes, refresh the plan if needed and obtain a fresh exact-base review.
- Roadmap: Stage 1, restaurant seating and meal service.
- Question: when a cook accepts a demand-backed kitchen task while meal orders are already pending, does the first engine boundary that starts the cook's task persist assignment of those pending orders to the cook's available preparation slots?
- Context only: the manager-reported Candidate A Run2 stop at sim73854/rev1199 occurred before another engine advance. Its empty preparation state is consistent with the existing boundary ordering, but it does not establish whether the next boundary starts the cook and assigns the orders. Do not inspect, resume, query, migrate, or otherwise access that preserved Run2 or its database/API.

## Goal and limits

Add one focused database-backed service-path test that answers the question above through the real `advance_run` boundary. Treat it as a characterization of the current contract, not a presumed bug or a change to kitchen scheduling. Keep task creation, cook acceptance, activity start, order assignment, slot ownership, and causal event links on their existing paths. Do not change provider behavior, meal timing, table allocation, capacity policy, task ranking, or the active Run2.

No feature-map, roadmap, or ADR update is needed if the current behavior already satisfies the test and implementation changes no behavior. If the test exposes a mismatch, stop after the bounded diagnosis and obtain a separately reviewed implementation JIT before changing runtime behavior.

## Current source path on the pinned base

1. A seated diner has a persisted `MealRequest` with `PENDING` status and a persisted `ORDER_PLACED` cause. The test fixture must preserve the Stage 1 invariant that a restaurant request has its active table/cohort claim; do not create a physically impossible queued diner with an order.
2. `world/services.py::_ensure_meal_work` creates an available `KITCHEN_PREPARATION` `StaffTask` for uncovered pending demand, accounting for capacity at available/offered and claimed/paused same-location tasks.
3. `freeze_decisions` freezes the eligible cook's typed `StaffWorkOption`; the test answers the exact task-accept option, and `_apply_boundary` claims that task and creates its cook activity. At this point the pre-existing requests must still be pending and no `MealPreparation` exists. This proves acceptance alone did not bypass the engine start boundary.
4. `world/engine.py` emits `PREPARATION_STARTED` when the kitchen activity starts and the task has pending same-location orders without active preparations. The event identifies the task, cook and activity.
5. `world/services.py::advance_run` persists boundary events, then handles each persisted `PREPARATION_STARTED` through `_apply_meal_preparation_started`, which delegates to `_assign_meal_preparations`. That path locks free `MealCookSlot` rows and pending requests, assigns FIFO, emits `ORDER_ASSIGNED`, creates `MealPreparation`, links it to its slot, and changes the request to `PREPARING`.

Relevant existing coverage on the pinned base:

- `world/test_services.py::MealServicePersistenceTests::test_cook_work_exists_only_for_bounded_pending_meal_demand` checks the pre-start pending state after accepting a task, but stops before `advance_run` starts it.
- `test_accepted_cook_fills_independent_slots_from_oldest_orders` calls `_assign_meal_preparations` directly, so it does not prove engine event emission or service persistence wiring.
- `test_late_order_fills_free_slot_of_a_cook_already_preparing_another_order` covers later demand entering an already active cook's free slot, not a newly accepted cook starting against previously pending orders.

These helpers and cases do not currently provide the end-to-end assertion below. Recheck this coverage after Stage3 03d merges; do not add a duplicate test if its merged tests already cover this exact path and causal state.

## Acceptance behavior

In `MealServicePersistenceTests`, arrange one eligible cook physically at the kitchen, a configured meal slot capacity of two, and two seated diners with valid active table claims and two distinct, persisted `ORDER_PLACED` events/requests at the same service location. Give the requests different creation sequences so FIFO order is observable. Ensure no claimed kitchen task or active preparation already covers them.

Call `_ensure_meal_work`, freeze only the selected cook's real packet, answer the matching accept option, and apply that boundary. Assert the task has exactly one owner and linked cook activity, both requests remain `PENDING`, and there are no preparation rows. Then call `advance_run` once. Arrange the cook's location and task timing so this is the first boundary at which its activity starts; if the existing SimPy contract necessarily yields an intervening boundary, assert the persisted state at each boundary and advance only to the first `PREPARATION_STARTED` event.

At the start boundary, assert all of the following from persisted rows and linked events:

- Exactly one `PREPARATION_STARTED` event identifies the accepted task, its cook and the task activity; its simulation time equals the engine boundary time.
- Both requests are `PREPARING`, in FIFO request order, with exactly one preparation each; no other request is assigned and no preparation is yet complete/ready/served.
- Each preparation points to the accepted task and a distinct free cook slot; each slot's `current_preparation` points back to that preparation.
- Each `ORDER_ASSIGNED` event points to its own request's `ORDER_PLACED` event through `causal_event_sequence`, and to the accepted cook decision through `causal_decision`; its payload identifies the same request, task, cook and slot as the persisted rows. Each preparation's causal event is its assignment event.
- No duplicate `PREPARATION_STARTED`, assignment event, preparation, or slot claim is persisted for this start boundary.

The behavior is satisfied if the ordinary `advance_run` path produces this state. A failure is a concrete mismatch in event reachability/order, persistence, FIFO, slot linkage, or causal provenance; do not infer failure from the preserved Run2's pre-advance snapshot.

## Failure proof and verification, after the gate clears

1. Only after a separate implementation assignment, fetch and fast-forward the `main` checkout per repository instructions. Confirm PR #194 is merged and create a fresh short-lived implementation worktree from the exact current main SHA. Read the merged 03d diff and current simulation invariants, feature-map and roadmap; verify no newer change altered the meal-order/kitchen-start path or added equivalent test coverage. Refresh this JIT to exact paths/functions and obtain owner-owned GPT-6 Luna/medium plan review before source edits.
2. Reconfirm the existing tests on the refreshed base. Add one service-path test with assertions above only if no merged test already provides that coverage.
3. Establish a behavior-specific RED by temporarily bypassing the `advance_run` handling that applies a persisted `PREPARATION_STARTED` event (or equivalently suppress that event in the test mutation). The new test must fail because both requests remain pending and no linked assignments/preparations appear. Restore the production path immediately and verify the focused test passes. Do not claim a RED if the mutation fails for setup or an unrelated assertion.
4. If baseline code fails the acceptance behavior, do not patch in this characterization slice. Preserve the exact failing test/output, source diff and causal state, then draft a separate behavior-fix JIT for owner review. If baseline passes, record the result through Git history and close this characterization slice without runtime changes.
5. The implementation validation gate, if reached under a later assignment, is the single focused test and directly affected `MealServicePersistenceTests` cases, followed by the repository's pre-commit gate on commit. No live simulation, external provider, hosted inference, or Stage1 run database is needed.

## Stop, cleanup and handoff

- Stop without source edits if a separate implementation assignment is absent, PR #194 is not merged, the exact-main refresh/re-review is missing, or the merged/newer diff changes assumptions/interfaces in this plan. Report the exact overlap and clearing event.
- Stop if fixture construction cannot represent a seated pending meal with a valid active table claim, if the service path emits no attributable start event, or if the proposed test cannot distinguish the engine-start path from direct helper assignment. Return a precise blocker rather than weakening the assertions.
- Do not access or clean the preserved Run2 ID2 project/database/API. It is not evidence required by this test and remains under its owner custody.
- For a later implementation assignment, use only a fresh, identity-verified disposable test database/project in the implementation worktree. Remove that exact project and named volume after the focused test/evidence review, then verify the exact identities are absent. Do not clean shared or unrelated containers, databases or volumes.
- Current goal ends with the reviewed plan handoff or precise blocker. No source edits, test execution, API/Run/provider work, plan PR publication or resource cleanup is authorized in this goal.
