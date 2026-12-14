# Stage 4C: Two-worker housekeeping category claim study

Status: refreshed proposed just-in-time study plan, based on exact `main@ba5b87c3bdce409ca1d6067a6174d939f57731e4`. Plan-only handoff. No behavior change, test run, database, API, simulation run, provider or model work is authorized by this document.

## Question and bounded scope

Determine whether the existing typed housekeeping work-kind option with deterministic engine-side target selection remains correct and understandable when two eligible workers receive the same frozen set of two concrete tasks and both accept in one decision boundary. The first worker's application claims the first stable target; when the second worker's frozen category is applied later in the same boundary, that target is now stale and the second worker must select the other eligible task. This is the stale-target/atomic-claim case. This handoff does not implement or behaviorally test the separate concrete-target alternative described in section C of [spatial interaction and action selection](../../../docs/v2/spatial-interaction-and-action-selection.md).

This is only the two-staff/two-task housekeeping case. It does not implement capability discovery, change option vocabulary, alter task generation or category offer lifecycle, or select a general action-selection architecture. Stage 4 attention/perception and Stage 5 water travel are excluded.

## Current source contract and integration gate

The source audit is refreshed against `main@ba5b87c3bdce409ca1d6067a6174d939f57731e4`:

- `world/rules.py::build_options` (definition at line 171; room-cleaning candidate construction around lines 827-845) emits one `StaffWorkOption` with stable sorted `candidate_task_ids` and no provider-visible concrete target.
- `world/services.py::_select_room_cleaning_task` (line 2229) re-queries only that frozen candidate set, filters current status, owner, availability, expiry, worker eligibility, knowledge, access, route, deferral and shift constraints, and locks eligible task rows with `select_for_update()` before deterministic target/code ordering.
- `world/services.py::_apply_boundary` (line 2856) starts its own `transaction.atomic()`, locks the boundary and run, and processes answered requests in stable `person_id` order. Its `StaffWorkOption` category-claim arm (around line 4413) selects a current task and revalidates/claims it within that same transaction. If no candidate remains it records `CLAIM_CONFLICT` with `outcome=no_eligible_work`; a stale selected candidate follows the existing conflict path.
- `world/models.py::StaffTask` has a unique `(run, code)` constraint and an owner/status consistency check. The owner field is one-to-one, so one person cannot own two tasks; task-row locking and the run-scoped boundary transaction serialize same-boundary claims.
- Existing coverage includes a one-worker stale category choice when its only candidate becomes complete (`world/test_services.py::test_stale_direct_category_claim_applies_conflict_without_immediate_identical_refreeze`) and two direct-report acceptances competing for one task (`test_overlapping_category_acceptances_claim_one_task_and_close_the_loser`). Neither directly covers two workers holding the same two-task direct-choice snapshot, one candidate becoming stale, and both applying in one boundary.

Stage 2 sleep-duration work is merged in PR #206 at `6483ca200de0d216a2bbd30147cbeaa7131acf57`. It carries shift context in the frozen packet but does not alter staff-task candidate selection or claiming. Stage 3 typed notice-belief projection is merged in PR #194 at `6cb9da653e82504227cb91a3e1c3c55a845a5fa3`; its packet projection is distinct from `build_options` and the staff-task claim path.

The Stage 2 interface dependency is cleared by merged PR #206. No Stage 2 source handoff remains a blocker for this study; the current-main audit above is the source of truth for the shared modules.

Stage 3 PR #200 remains OPEN/DRAFT and plan-only at head `3f1b7033260f2a2891c2b9bce754f1fcf0dfb592`, based on `main@a662a0c1b09db6a4f83d99421f5e8c3ddcc97e5`. Its corrected 03e plan and PR body place read-interpretation preparation before persistence, then persist completed Activity/read event/Evidence in `advance_run`'s run-locked `transaction.atomic()` block (`world/services.py::advance_run`, lines 5176, 5267-5274, and notice-read persistence around 6094-6129). The 04c staff-task claim is instead in `_apply_boundary`'s distinct transaction (line 2856 onward). The transactions are separate; both serialize by locking the Run row, but the 04c acceptance case does not consume Stage 3 notice state or packet fields. The current 03e proposal therefore creates no behavioral or transaction dependency for the 04c study.

There is only a structural same-module integration consideration: Stage 3 expects future edits in `world/services.py`, `world/rules.py`, and packet/knowledge modules, while 04c's minimum acceptance is a focused `world/test_services.py` behavior test and requires no production source change unless the test disproves current behavior. Keep PRs serialized by the manager. If the 04c test demonstrates a runtime defect, stop before changing production code and produce a separate exact-main implementation JIT after checking the then-current Stage 3 diff. The exact source audit finds no Stage 3 merge prerequisite for that test-only study, but this plan does not itself authorize running tests or changing source; obtain a separate implementation goal first.

## Falsifiable study case

Use one deterministic, isolated service fixture with two eligible housekeepers and exactly two available, known, reachable guest-room cleaning tasks. Freeze both worker packets before applying either choice and verify each category option contains the same two task IDs and exposes no concrete room identity to the provider. Set both saved answers to the category option. Apply the one boundary once. In stable `person_id` order, the first worker should claim the first target ordered by target-location code then task code. The second worker's already-frozen candidate list still contains both tasks, but revalidation must see that the first target is now claimed and select the remaining available task.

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

- This plan is now refreshed to exact main `ba5b87c3`; obtain fresh independent exact-head review before any study implementation. PR #200 remains plan-only and unchanged.
- For an implementation handoff, add only behavior coverage for the identified direct category-claim gap; retain existing offer and stale-choice coverage. Demonstrate that the new stale-target assertion fails when current status/owner revalidation is deliberately removed, then restore it. Do not claim this fixture proves row-lock necessity. Run only the focused service/rules suites and required repository checks for the eventual source PR.
- Stop and return to the manager if the exact current code already proves the same two-worker/two-task acceptance with equivalent behavior coverage, if the realistic stale transition cannot be represented without changing unrelated simulation state, or if Stage3's later exact source diff changes `build_options`, `_select_room_cleaning_task`, the `StaffWorkOption` claim arm, or its task-claim tests. A change confined to notice read/observation persistence in `advance_run` is not by itself a blocker; record the exact diff and keep the claim test/production scope disjoint.
- No DB/API/run/provider/model calls, test execution, or resource cleanup in this plan-only assignment.

## References

- [Stage 4 roadmap row](../../../docs/v2/roadmap.md)
- [Action selection candidate C](../../../docs/v2/spatial-interaction-and-action-selection.md#c-purpose-affordances-and-work-selection)
- [Feature map, housekeeping and room access](../../../docs/v2/feature-map.md)
- [V2 simulation invariants](../../../docs/v2/simulation-invariants.md)
- [ADR-0010, shared staff tasks and housekeeping entry](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md)
- [ADR-0040, category-level housekeeping work](../../../docs/decisions/0040-category-level-housekeeping-work.md)
- [7b.1 housekeeping work selection JIT](./07b1-housekeeping-work-selection.md)
