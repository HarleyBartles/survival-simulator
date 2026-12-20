# Run boundary completion operation JIT

## Exact source base and scope

- Main base: `24f22bd1ce7190bb258e6068c2951d96e681beec`.
- Owner branch also contains reviewed, isolated commits `0eb21858f027fcaf16d0250d63315927cdfe77ec` and `e7963ff593d5b08124b1cf149dfae968b38419b3`; neither changes the post-choice completion range below.
- Current owner source: `world/services.py::_apply_boundary`, from `resolution = resolve_touched_room_visits(...)` through the function return (currently lines 2891-2940).
- Proposed destination: `world/runtime/boundary_completion.py`, an inert-package runtime operation. `world.services._apply_boundary` remains the caller, transaction/lock/fence owner, and compatibility entry point.

## Source-grounded responsibility

`_apply_boundary` already applies each answer in stable person order and then completes the persisted boundary as one SQL operation. Its completion tail has a distinct responsibility from option-specific domain work: resolve touched room visits; merge retry and activity-history causes; set Boundary APPLIED; write Activity history; update versioned history coverage; increment Run revision and set RUNNING; create a front reception task when required; freeze retry decisions; complete the optional fenced command; and return the number of activities created.

This is a cohesive Run-owned completion operation. Move the whole contiguous tail into `world.runtime.boundary_completion.complete_applied_boundary(...)`; do not split its steps or move any choice handler, common per-choice `DecisionEventName.APPLIED` event, or provider work. The caller continues to invoke it inside the existing `run_unit_of_work` atomic scope, after all choices and the same-time room-visit choice resolution. The extracted function must not create a transaction, lock a row, acquire/change a fence, commit, call a provider, or construct/invalidate the retained runtime.

Pass existing mutable accumulators and collaborators explicitly. Keep current call-time resolution in `world.services` for `resolve_touched_room_visits`, `_cleaning_window_open`, `_record_cleaning_window_skip`, `_record_room_visit_experience`, `_release_room_visit_task`, `record_boundary_activity_history`, `_ensure_front_reception_service_task`, `freeze_decisions`, and `complete_run_command_locked`. Keep command completion lookup conditional on `command_id`, as it is now. The module must not import `world.services`.

## Contracts to preserve

Keep the exact order: touched room-visit resolution and its writes; Boundary APPLIED; Activity history append; history coverage projection; Run revision/status save; reception task/retry merge; retry refreeze; optional command completion; activity count return. Preserve the current activity/event sequence cursor and cause map, person-code retry set semantics, Run history contract v1 coverage values and update fields, patch behavior of service-resolved callbacks, return value, exception propagation, and rollback of all writes through the caller's transaction. In particular, command completion must remain after boundary/revision/refreeze writes and under the same owner/fencing arguments.

## Behavior evidence and validation

The existing behavior tests exercise these contracts through the real service caller: `world.test_services.SharedIntentActionPhaseTests.test_intention_phase_rollback_retry_and_post_commit_replay_are_single_application`, `world.test_services.KnownWaterSourceCompositionTests.test_phase_action_rollback_retry_and_post_commit_replay_are_single_application`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events`, and the existing room-visit success tests around `_apply_boundary`. These assert rollback/retry single application, applied decision/boundary state, causal writes and private room-visit outcomes. Re-run the relevant tests and the focused owning modules after extraction; do not add a test that checks imports, line counts, or module shape. Add a new behavior test only if execution identifies a concrete missing assertion, and prove it red by breaking the behavior it protects before restoring the implementation.

Before source edits, obtain fresh exact-plan review on this JIT. After the move, obtain fresh read-only exact-diff review and run the focused validation, compile check and `git diff --check`. Preserve all implementation and plan changes in the owner branch for manager integration into the rolling accumulation PR; do not create a separate PR or edit the shared integration branch.
