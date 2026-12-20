# Kitchen preparation boundary extraction JIT

Status: reviewed implementation candidate on exact base `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`.

## Goal

Move the complete persisted kitchen-preparation boundary transition from the compatibility service into the existing `world.kitchen.preparations` domain owner. This boundary reconciles completed/burnt engine preparation results, refills a claimed cook's released slots, and finishes the cook task and running work Activity when its eligible kitchen demand is exhausted. It is one persisted lifecycle operation, not a generic service framework.

## Source map and owners

- `world.kitchen.task_demand.ensure_meal_work` creates demand-backed kitchen work. Its task availability and meal-window/occurrence gates remain unchanged.
- `world.staff_work_task_choices` owns the shared staff acceptance, voluntary/duty choice, pause/release and task-owner transitions. Kitchen slot release on task release remains there.
- `world.kitchen.preparations` already owns meal task-start lookup, slot/order assignment, preparation start, durable outcome persistence, and slot refill. Add the final preparation-boundary operation here so the kitchen domain owns the persisted lifecycle transition as a unit.
- `world.engine` owns transient SimPy processes, preparation timers, attendance/burn decisions and same-time arrival-before-finish ordering. Keep this unchanged; it supplies `result` and boundary events.
- `world.services.advance_run` remains the caller and owns `transaction.atomic`, Run row lock, source revision check, lease/fence check, event persistence/causal sequence, snapshots, invalidation and safe runtime reconstruction. It calls the domain operation only after boundary events have been persisted.
- Preserve `world.services._apply_meal_preparation_boundary` as a compatibility wrapper. Existing service-level names and callers remain available while the domain module becomes the implementation owner.

## Exact implementation

Move the body of `_apply_meal_preparation_boundary(run, result, tasks, activities, persisted_events)` into `world.kitchen.preparations.apply_preparation_boundary` and have the service wrapper delegate to it. The domain operation continues to call `persist_meal_preparation_results`, use the passed task/activity/event snapshots, return the completed cook-code set, and preserve the current sorted ready-task iteration and event ordering. Move only the imports that become domain-owned. Do not add a new model, schema, API, setting, policy, callback framework or runtime-delivery mechanism.

When all preparations and eligible pending requests for a claimed task are absent, retain the existing guarded transition: require the running cook work Activity, complete it and the owned StaffTask at the boundary timestamp, clear the task owner, append StaffWork COMPLETED then Activity COMPLETED with the same causal source chain, and add both rows to `persisted_events`. A paused task or a task with active preparations/pending requests remains unfinished. Preserve failed/burnt request retry state and same-deadline takeover behavior in the existing preparation/engine owners.

## Compatibility and behavior evidence

No behavior or public import is intentionally changed. Keep the `world.services` wrapper name and `advance_run` call. Do not move `advance_run`, transaction/lock/fence/revision handling, event materialization/sequence assignment outside the existing operation, scenario construction, staff choices, engine process ownership, or API projections.

The acceptance path is the existing service-level test `MealServicePersistenceTests.test_cook_completion_releases_its_slot_and_eating_serves_once`, extended only to assert the persisted cook-task and work-Activity terminal state plus the ordered, source-linked completion events. The test already traverses `advance_run`, the engine boundary, persisted ORDER_READY event, kitchen persistence, slot release and later serving; it does not merely import or call a new module. Establish the assertions on the exact pre-extraction code, mutate the completion behavior to prove the assertion fails, and restore before extraction.

Preserve and run the existing adjacent contracts:

- `test_meal_assignment_failure_rolls_back_advance_and_can_retry_once` for atomic rollback and one durable assignment on retry;
- `test_preparing_meal_survives_database_boundary_reconstruction` for safe reconstructed runtime from durable preparation state;
- `test_released_running_meal_keeps_deadline_and_reports_live_owner_during_takeover`, `test_rostered_post_shift_cook_accepts_d1_takeover_without_resetting_deadline`, and `test_unattended_timer_burn_persists_and_reopens_the_same_order` for task release/takeover, frozen deadlines, attended/burn outcomes and retry;
- engine tests `test_each_meal_order_finishes_on_its_own_prep_timer`, `test_same_second_kitchen_arrival_precedes_prep_finish`, and `test_accepted_cook_starts_takeover_of_unassigned_running_preparation` for independent timers and exact SimPy ordering.

Run the focused kitchen/service and engine tests, then the full serial Django suite as required for backend source changes. Keep one test command per owner-isolated helper schema at a time; clean only this worktree's exact helper and verify it is absent.

## Stop conditions and interpretation

Stop if this move requires changing event order/causality, current transaction or runtime ownership, staff policy/eligibility, delivery, or rollover. Do not change slot/duration defaults, D1 options, provider behavior, ordinary kitchen demand, API/schema, or active-cleaning rollover. This is a mechanical ownership extraction; it supplies no calibration, population, causal or service-capacity evidence.

## Handoff

Commit the reviewed JIT before source/test changes. Obtain a fresh exact-plan review, then make the behavior-test change and mutation proof, implement the move, run the focused and full serial suites, and obtain a fresh independent exact-diff review. Deliver exact base/head, commits, validation results, review result, and helper cleanup state to the manager for rolling accumulation. Do not edit the shared integration branch or manager-owned parent/knot map.
