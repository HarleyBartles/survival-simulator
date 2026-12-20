# `advance_run` paired connection-door state reconciliation JIT

Status: completed; source extraction integrated on PR #356 at shared head `c96dc00f` as commit `0c08bc47`. The current shared descendant is `d4d40a30`; it adds scenario bootstrap source and planning updates, with no changes to `world/services.py` or `world/runtime/advance_connections.py` relative to c96. The exact reviewed source base was `ec4d7e1eeeaf1035f41102be000ae586bee99cc6`; source behavior and validation are recorded below.

## Bounded responsibility

Extract only the paired connection-door state reconciliation from `world.services.advance_run` into `world/runtime/advance_connections.py`. The operation locks the Run's connection rows, validates each persisted door transition against ordered materialized source events, static geometry and current reciprocal pair state, reconciles the resulting engine connection snapshots with the validated transitions, then bulk-updates the locked rows.

Keep `advance_run` responsible for the outer atomic transaction, Run-first lock/revision/owner-fence checks, snapshot persistence, initial event materialization, meal-close and blocked-attempt causal checks, event bulk creation, physical exposure and notices, hotel domain handlers, decision freezing, command completion, runtime invalidation and public response. The extracted function must not open a transaction, lock the Run, alter revision/status, create events, complete commands or invalidate the runtime. It runs at exactly the current call point after blocked-attempt validation and before `WorldEvent.objects.bulk_create(event_rows)`.

## Exact source map and behavior

At exact base `ec4d7e1eeeaf1035f41102be000ae586bee99cc6`, `advance_run` starts at `world/services.py:5867`; its main `transaction.atomic` begins at 5957. The source block is `world/services.py:6094-6174`; it is now implemented in the working tree as `world/runtime/advance_connections.py` and called at the same position. The `73778cff..ec4d7e1` integration delta is limited to the repository decomposition plan, a JIT, and Run-list API projection files; `world/services.py` and this source hunk are unchanged. The block locks every `current_run.connections` row with `select_for_update().select_related("origin", "destination")`, builds both direction lookups, then processes only the four restaurant/connection door transition kinds sorted by `(simulation_time, sequence)`.

Preserve the existing validation order and errors: require two distinct string endpoints; require restaurant transitions to identify the restaurant entrance; derive canonical door identity and static geometry; require both same-Run reciprocal connection rows with identical expected geometry and the expected prior locked/unlocked state; validate each engine result has a reciprocal direction and matching boolean state; then apply the state and bulk-update all locked rows. Keep the current `connection_states` initialization and transition sequence behavior, including multiple ordered transitions. Preserve the existing behavior when there are no door transitions, including the connection-row lock/query and bulk-update call.

The helper accepts `current_run`, `event_rows`, `result`, `locations_by_code`, and the connection model / door-identity / geometry collaborators explicitly. The current call passes `Connection`, `_connection_door_identity`, and `doorway_between` from `world.services`, preserving the service lookup and patch path. It imports only stable event kinds and `DecisionError`; it does not import `world.services`, use a service locator, narrow the locked queryset, or move blocked-attempt causal linkage into this child.

## Transaction, ordering and compatibility

The connection locks and bulk update remain in the caller's existing SQL transaction, after meal-close and locked-door source checks and before event-row insertion. If any later event/domain write fails, the connection-state changes roll back with the Run snapshot, events and the rest of that boundary. Do not move this helper before causal validation or after event insertion: the order determines both error precedence and the rollback scope.

Keep the `advance_run` public signature and all service wrappers unchanged. No schema, API, provider, SimPy, event-order, connection identity, geometry, topology, or decision behavior change is intended. Exact `world.services` call-time injection preserves model/helper patchability. The event materialization module and prior peer slices are already integrated at base 737; this child only owns the connection-state hunk.

## Existing behavior coverage and validation

Use existing public-path coverage; do not add shape/import tests. `world.test_services.LockedDoorPersistenceTests.test_scenario_lock_sign_and_owner_failure_persist_as_separate_causal_facts` proves a successful lock event, sign causality, owner-only blocked crossing, and reciprocal connection state update. `test_entrance_transition_revalidates_prior_state_and_geometry_atomically` proves stale prior state and altered geometry fail atomically. `test_reception_lock_source_endpoint_mismatch_rolls_back`, `test_reception_lock_source_after_failure_sequence_rolls_back`, and `test_same_time_lock_source_after_failure_sequence_is_rejected` cover causal-source rejection around the transition. `test_locked_failure_without_v2_recipient_metadata_rolls_back` exercises a later persistence failure after connection reconciliation and checks that the whole advance is rolled back.

Run `world.test_services.LockedDoorPersistenceTests`, then `world.test_services` and `world.test_run_runtime_commands`, plus Django system checks, `py_compile` and `git diff --check`. Obtain fresh exact-plan review before source edits and a fresh exact-diff review on the final candidate. The diff review must verify ordering, reciprocal states, error precedence, call-time collaborator injection, and atomic rollback. Do not add new tests unless the exact audit identifies a material uncovered behavior; any such assertion needs a targeted mutation witness.

## Stop and rollback

Stop before source edits if the connection operation requires earlier event/Run locks, if tests patch an unpreserved service collaborator, or if moving it changes validation/error ordering. Keep the connection operation in `advance_run` if no one-way module boundary remains. Revert only this isolated extraction if behavior, lock ownership, event order, prior-state validation, or rollback differs.
