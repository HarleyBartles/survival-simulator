# Stage 4C: Two-worker housekeeping category claim study

Status: refreshed test-only implementation JIT for the manager-assigned two-worker/two-task characterization. Fresh exact-plan review is required before tests. This goal authorizes only a focused `world/test_services.py` test, its falsifiable mutation/restored cycle, and the owned helper DB needed to run it. No production behavior change, API/Run/provider/model operation, or other-owner resource use is authorized.

Base: `main@35b491d2c9386265308f7743e749dad510ccbbc6`.

## Question and bounded scope

Determine whether the existing typed housekeeping work-kind option with deterministic engine-side target selection remains correct and understandable when two eligible workers receive the same frozen set of two concrete tasks and both accept in one decision boundary. The first worker's application claims the first stable target; when the second worker's frozen category is applied later in the same boundary, that target is now stale and the second worker must select the other eligible task. This is the stale-target/atomic-claim case. This handoff does not implement or behaviorally test the separate concrete-target alternative described in section C of [spatial interaction and action selection](../../../docs/v2/spatial-interaction-and-action-selection.md).

This is only the two-staff/two-task housekeeping case. It does not implement capability discovery, change option vocabulary, alter task generation or category offer lifecycle, or select a general action-selection architecture. Stage 4 attention/perception and Stage 5 water travel are excluded.

## Current source contract and integration gate

The source audit is refreshed against `main@35b491d2c9386265308f7743e749dad510ccbbc6`. PR #218 changed only one Stage1 row in `.agents/roadmaps/version-two/roadmap.md`; the 04c source seams and test files are unchanged from the reviewed e314 base:

- `world/rules.py::build_options` (definition at line 171; room-cleaning candidate construction around lines 827-855) emits one `StaffWorkOption` with stable sorted `candidate_task_ids` and no provider-visible concrete target.
- `world/services.py::_select_room_cleaning_task` (line 2230) re-queries only that frozen candidate set, filters current status, owner, availability, expiry, worker eligibility, knowledge, access, route, deferral and shift constraints, and locks eligible task rows with `select_for_update()` before deterministic target/code ordering.
- `world/services.py::_apply_boundary` (line 2857) starts its own `transaction.atomic()`, locks the boundary and run, and processes answered requests in stable `person_id` order. Its `StaffWorkOption` category-claim arm (around line 4414) selects a current task and revalidates/claims it within that same transaction. If no candidate remains it records `CLAIM_CONFLICT` with `outcome=no_eligible_work`; a stale selected candidate follows the existing conflict path.
- `world/models.py::StaffTask` has a unique `(run, code)` constraint and an owner/status consistency check. The owner field is one-to-one, so one person cannot own two tasks; task-row locking and the run-scoped boundary transaction serialize same-boundary claims.
- Existing coverage includes a one-worker stale category choice when its only candidate becomes complete (`world/test_services.py::test_stale_direct_category_claim_applies_conflict_without_immediate_identical_refreeze`) and two direct-report acceptances competing for one task (`test_overlapping_category_acceptances_claim_one_task_and_close_the_loser`). Neither directly covers two workers holding the same two-task direct-choice snapshot, one candidate becoming stale, and both applying in one boundary.

Stage 2 sleep-duration work is merged in PR #206 at `6483ca200de0d216a2bbd30147cbeaa7131acf57`; the current roadmap records its former 04c interface dependency as cleared. Stage 3 typed notice-belief projection is merged in PR #194 at `6cb9da653e82504227cb91a3e1c3c55a845a5fa3`; its projection is distinct from `build_options` and the category claim path. The current roadmap says Stage3 notice-observation settlement is not a prerequisite for this isolated case. This refresh does not inspect any in-flight Stage3 PR, branch, worktree or owner resource. If a later Stage3 source change touches `build_options`, `_select_room_cleaning_task`, the `StaffWorkOption` claim arm, or these task-claim tests, refresh and re-review against that exact main before continuing.

The Stage1 meal-close causal-link persistence added to `advance_run` after the prior 04c source audit, but it does not change the named option generation, category selector, `_apply_boundary` claim arm, or claim tests. At the current base, those exact 04c seams remain as cited above. No Stage2 or Stage3 behavior/interface dependency blocks this test-only characterization.

## Falsifiable study case

Add one deterministic, isolated service test with two eligible housekeepers and exactly two available, known, reachable guest-room cleaning tasks. Freeze both worker packets before applying either choice. Assert both `StaffWorkOption`s have `task_id is None`, contain the same two sorted task IDs, and do not expose a concrete target. Save both category answers and apply that one boundary. In stable `person_id` order, the first worker must claim the first task ordered by target-location code then task code. The second worker's unchanged frozen set must revalidate current task state and claim the remaining task. Assert each task has the expected distinct owner, exactly one associated work activity, and its `causal_decision` is that owner's frozen request. Reapply the already-applied boundary and assert the existing `already_applied` guard fires without changing task owners, activity counts, or claim-event count.

Acceptance matrix:

| Case | Frozen/current condition | Expected persisted behavior | Falsifier or limit |
| --- | --- | --- | --- |
| Same-boundary two-worker claim | Both workers' frozen category options contain the same two task IDs; both accept in one boundary. The first stable person claims the first stable eligible target. | The second worker revalidates its unchanged candidate list against current task state and claims the other task. Each task has one owner and one active work activity; the second acceptance causally identifies its claimed target. | Mutate selection to return the already-claimed first candidate without trying the remaining candidate. The second worker must fail to claim the second task and the distinct-claim assertion must fail. Restore selection afterward. |
| Stable ordering | Reverse task fixture insertion order while keeping persisted person and task IDs unchanged. | Assignment remains the same according to target-location code then task code. | Any difference is reported as an ordering dependency; do not invent a new ordering rule in this study. |
| Boundary replay | Reapply the already-applied boundary. | No second claim or activity is created. | A duplicate claim/activity fails the acceptance. |

This single-transaction case proves same-boundary serialized claim behavior and duplicate prevention. It does not establish that removing `select_for_update()` would change behavior and must not be presented as a concurrent-transaction lock test. Do not use source-text or code-shape assertions.

The study proves same-boundary serialized claim behavior and duplicate prevention, not simultaneous multi-process API contention or the necessity of each row lock. A separate true concurrent transaction stress test is out of scope unless exact code review shows the run/boundary/task locks do not cover this path.

## Comparison and measurements

Record the current category option count and serialized packet bytes, task assignments, claims and activities, causal task IDs, query count/time if readily measured, and each worker-facing reason. A hypothetical concrete-target packet can be described analytically as presenting one choice per concrete task, but it is not an executable control arm or evidence about provider preference because production has no such adapter. Do not infer preference quality from one selected room.

Decision rule: retain the existing category plus deterministic claim if both frozen acceptances bind to the two currently eligible tasks in stable order and each outcome is explainable. Recommend further design only if the stale target causes a lost eligible task, duplicate ownership/activity, unexplained outcome, unstable order, privacy leak, or a material packet/interaction cost visible in the fixture. This plan does not preselect a capability-discovery architecture.

## Validation and stop conditions

- Obtain fresh independent exact-plan review on this base before test edits. Add only the new test to `world/test_services.py`; do not edit production code, models or migrations. Existing function-level behavior should satisfy the new case; if it does not, preserve the failing result and stop for a separate production-change goal.
- Run only the new test, the directly relevant staff-work service tests, and the focused service suite through the standard worktree helper. Before setup, record the exact helper project, DB/user, ports, container/volume, purpose and finite cleanup deadline. Remove that exact project with `worktree-remove --check/--apply` immediately after the cycle, pass or fail, and verify its project-labeled container and volume are absent. Do not inspect or touch other projects.
- Prove the test is falsifiable by temporarily disabling current availability/owner filtering in `_select_room_cleaning_task`, allowing a later claim to overwrite the first task's owner. Confirm failure at the earlier first-task owner assertion, not the later remaining-task assertion. Restore the selector and rerun the focused suite. Do not claim this fixture proves row-lock necessity or multi-process contention.
- Stop and return to the manager if the exact current code already has equivalent behavior coverage, if the stale transition cannot be represented without changing unrelated simulation state, if the test exposes a behavior defect, or if a later Stage3 source diff changes one of the named seams. Stage3 notice read/observation persistence in `advance_run` alone is not a blocker.

## References

- [Stage 4 roadmap row](../../roadmaps/version-two/roadmap.md)
- [Action selection candidate C](../../../docs/v2/spatial-interaction-and-action-selection.md#c-purpose-affordances-and-work-selection)
- [Feature map, housekeeping and room access](../../roadmaps/version-two/feature-map.md)
- [V2 simulation invariants](../../../docs/v2/simulation-invariants.md)
- [ADR-0010, shared staff tasks and housekeeping entry](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md)
- [ADR-0040, category-level housekeeping work](../../../docs/decisions/0040-category-level-housekeeping-work.md)
- [7b.1 housekeeping work selection JIT](./07b1-housekeeping-work-selection.md)
