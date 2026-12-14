# JIT: Assign pending meal orders when a cook task starts

- Status: implementation assignment active on refreshed exact base `main@ed429d4f28d31a68be778be5c29865d3662eac4b`. The JIT passed exact review at `eacc84b8` before the characterization test was added. PR #192 merged at `7af0045e28e5ddcbec72ea2198734cdbab62cdee`; PR #189 added capacity-study plan documentation and PR #191 added the stage-first dashboard/roadmap updates. Neither changes simulation source; `7af0045e..7866963b` and `7866963b..ed429d4f` have no `world/` diff. PR #194's Stage3 03d source/test changes were checked at `6cb9da653e82504227cb91a3e1c3c55a845a5fa3`; they add notice-belief projection helpers and packet input in `freeze_decisions`, plus typed notice Evidence predicate use in `advance_run`, without changing meal-order persistence, `PREPARATION_STARTED` handling, `_apply_meal_preparation_started`, or `_assign_meal_preparations`. No changes landed in `world/engine.py` or `world/test_services.py`; added tests cover notice projection/privacy/paging, saved-packet compatibility and option isolation, not the planned new-cook `advance_run` assignment case. The assigned characterization test is in `world/test_services.py`; runtime code changes only if the unmutated test demonstrates an in-scope failure. This metadata refresh is the final-base review before exact-source review/PR. The preserved Run2 remains out of scope.
- Roadmap: Stage 1, restaurant seating and meal service.
- Question: when a cook accepts a demand-backed kitchen task while meal orders are already pending, does the first engine boundary that starts the cook's task persist assignment of those pending orders to the cook's available preparation slots?
- Context only: the manager-reported Candidate A Run2 stop at sim73854/rev1199 occurred before another engine advance. Its empty preparation state is consistent with the existing boundary ordering, but it does not establish whether the next boundary starts the cook and assigns the orders. Do not inspect, resume, query, migrate, or otherwise access that preserved Run2 or its database/API.

## Goal and limits

Add one focused database-backed service-path test that answers the question above through the real `advance_run` boundary. Treat it as a characterization of the current contract, not a presumed bug or a change to kitchen scheduling. Keep task creation, cook acceptance, activity start, order assignment, slot ownership, and causal event links on their existing paths. Do not change provider behavior, meal timing, table allocation, capacity policy, task ranking, or the active Run2.

No feature-map, roadmap, or ADR update is needed if the current behavior already satisfies the test and implementation changes no behavior. This assignment authorizes a narrow runtime fix only when the behavior-specific test demonstrates that the accepted cook-start boundary fails to assign the pending orders as specified below. Stop and hand off if the failure requires changes to task ranking, meal timing, table allocation, provider behavior, capacity policy, or any other behavior outside this JIT.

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

These helpers and cases do not provide the end-to-end assertion below on the merged Stage3 03d tree; that exact coverage check was repeated for this implementation assignment. Do not add a duplicate test if newer merged tests cover this exact path and causal state.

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

## Failure proof and verification

1. Use the assigned short-lived worktree refreshed onto exact main `ed429d4f28d31a68be778be5c29865d3662eac4b`. Recheck the listed invariants, roadmap and feature-map dispositions, the merged PR #194 source/test scope, and current relevant service/engine code. PRs #189 and #191 add no simulation source changes. The characterization test was added under the earlier exact-plan review at `eacc84b8`; this refreshed exact-plan review confirms the updated main base before final source review and PR publication.
2. Add one service-path test with the acceptance assertions above only if the merged tree still lacks equivalent coverage.
3. Establish a behavior-specific RED by temporarily bypassing the `advance_run` handling that applies a persisted `PREPARATION_STARTED` event (or equivalently suppress that event in the test mutation). The new test must fail because both requests remain pending and no linked assignments/preparations appear. Restore the production path immediately and verify the focused test passes. Do not claim a RED if the mutation fails for setup or an unrelated assertion.
4. Change runtime behavior only if the unmutated test demonstrates a concrete defect in this JIT's accepted cook-start assignment path. If baseline behavior passes, leave production code unchanged. If it fails, make only the smallest fix that restores the specified assignment, persistence, FIFO, slot and causal-link behavior. Stop and hand off any failure whose cause or remedy is outside that boundary. Include the fix in the exact-source review before opening a draft PR.
5. Run the focused test and directly affected `MealServicePersistenceTests` cases through the worktree's isolated MySQL test database, then perform the planned mutation proof. No live simulation, external provider, hosted inference, or Stage1 run database is needed. Obtain an exact-source review before opening a draft PR.

## Stop, cleanup and handoff

- Stop before source edits if the exact-plan review is not green or if the current source/test tree changes assumptions/interfaces in this plan. Report the exact overlap and clearing event.
- Stop if fixture construction cannot represent a seated pending meal with a valid active table claim, if the service path emits no attributable start event, or if the proposed test cannot distinguish the engine-start path from direct helper assignment. Return a precise blocker rather than weakening the assertions.
- Do not access or clean the preserved Run2 ID2 project/database/API. It is not evidence required by this test and remains under its owner custody.
- For this implementation assignment, use only a fresh, identity-verified disposable test database/project in the implementation worktree. Remove that exact project and named volume after the focused test/evidence review, then verify the exact identities are absent. Do not clean shared or unrelated containers, databases or volumes.
- This assignment authorizes only focused test/source work and its isolated disposable MySQL test cycle. It does not authorize live simulation/API/provider work or any access to the preserved Run2 ID2 project/database/API.
