# Same-time intention action-phase orchestration JIT

Status: refreshed against exact PR #358 head `d42fa41b477b38686a368dfc84a1719f2544895c`. The refreshed source map confirms the selected symbols and call site remain unchanged at d42. Independent exact-plan and exact-source reviews pass on the current candidate with the line references corrected.

## Bounded responsibility

Move `_selected_intentions_requiring_action` and the corresponding pre-advance action-phase gate from `world.services.advance_run` into `world/decision_orchestration.py`. The module already owns decision orchestration and remains inside the existing single `world` Django app. Preserve the service helper signature as a compatibility wrapper and make the new orchestration receive the helper, `freeze_decisions`, Activity model and open-status set as call-time dependencies so patches to `world.services` continue to work.

The operation reads the latest applied same-time intention selection for each person, ignores persisted or stale intentions not selected in an applied intention phase, excludes people with open Activities, and freezes an action-phase boundary only for remaining selected intentions that are still valid in the current catalog. If a new boundary with decisions is frozen, invalidate the supplied RunRuntime and return the existing action-phase response. Otherwise return no action-phase response and allow `advance_run` to continue normally.

Keep Run refresh, provider-owner checks, ruleset validation, pending-boundary admission, `freeze_decisions` transaction/fencing/command ownership, runtime boundary preparation, SQL application and provider recovery in `world.services` and their current owners. No provider call, Run execution, durable-event write or schema change belongs in this slice.

## Exact source and behavior evidence

At exact PR #358 head `d42fa41b477b38686a368dfc84a1719f2544895c`, `_selected_intentions_requiring_action` remains at `world/services.py:4150`; `advance_run` begins at `:4206` and invokes the action-phase admission at `:4226`. The next operation, `prepare_advance_boundary`, begins after this gate and owns one meaningful SimPy boundary preparation. The helper returns the latest applied same-time intention choice per person, ordered by person and descending boundary sequence, and only recognizes intentions in the active catalog. The gate filters out owners with an open Activity, then calls `freeze_decisions` using current owner/fence/command context. A successful action boundary invalidates warm runtime and returns without advancing simulation time.

Behavior coverage is in `world/test_services.py::SharedIntentActionPhaseTests.test_selected_intention_reopens_action_phase_from_persisted_rows_after_reload`, `test_intention_phase_rollback_retry_and_post_commit_replay_are_single_application`, `world.test_services.KnownWaterSourceCompositionTests.test_active_intention_without_feasible_actions_is_abandoned`, and `world.test_services.RunRuntimeRevisionReconciliationTests.test_revision_only_decision_derivation_invalidates_warm_runtime`. The exact source review confirms these existing tests continue to reach service patch points and preserve the boundary transaction, owner fence, command completion and runtime invalidation contracts.

## Validation and review

On exact d42, the combined notice, provider-attempt, notice-distribution, action-phase and Runtime-reconciliation suites passed 69/69 with Django system checks clear. A mutation that bypassed the gate made the persisted-row action-phase test fail because simulation time advanced between conditional decision phases. `py_compile`, `git diff --check` and changed-plan relative-link checks pass. Fresh exact-plan and exact-source reviews on d42 passed with no remaining findings.

Hand reviewed commits to the manager-owned rolling PR #358; do not create a separate PR or edit the shared branch. Reopen this scope if review shows the action-phase gate cannot preserve the existing `freeze_decisions` transaction, owner fence, command completion or service patch semantics.
