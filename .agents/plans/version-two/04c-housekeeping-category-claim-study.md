# Stage 4C: Two-worker housekeeping category claim study

Status: refreshed proposed just-in-time study plan, based on exact `main@5aa94a23ad34f7b6bae4667238a30249ff81adcd`. Plan-only handoff. No behavior change, test run, database, API, simulation run, provider or model work is authorized by this document.

## Question and bounded scope

Determine whether the existing typed housekeeping work-kind option with deterministic engine-side target selection remains correct and understandable when two eligible workers receive the same frozen set of two concrete tasks and both accept in one decision boundary. The first worker's application claims the first stable target; when the second worker's frozen category is applied later in the same boundary, that target is now stale and the second worker must select the other eligible task. This is the stale-target/atomic-claim case. This handoff does not implement or behaviorally test the separate concrete-target alternative described in section C of [spatial interaction and action selection](../../../docs/v2/spatial-interaction-and-action-selection.md).

This is only the two-staff/two-task housekeeping case. It does not implement capability discovery, change option vocabulary, alter task generation or category offer lifecycle, or select a general action-selection architecture. Stage 4 attention/perception and Stage 5 water travel are excluded.

## Current source contract and integration gate

The source audit is refreshed against `main@5aa94a23ad34f7b6bae4667238a30249ff81adcd`:

- `world/rules.py::build_options` emits one `StaffWorkOption` for eligible room-cleaning work, with a stable sorted `candidate_task_ids` snapshot and no provider-visible concrete target.
- `world/services.py::_select_room_cleaning_task` re-queries only that frozen candidate set at application time, filters current status, owner, availability, expiry, worker eligibility, knowledge, access, route, deferral and shift constraints, and locks eligible task rows with `select_for_update()` before deterministic target/code ordering.
- `world/services.py::_apply_boundary` holds a transaction and locks the boundary and run rows. A category acceptance selects a current task, then revalidates and claims it in the same transaction. If no candidate remains it records `CLAIM_CONFLICT` with `outcome=no_eligible_work`; a concrete candidate that becomes stale is recorded through the existing conflict path. The current same-boundary service path processes answered requests in stable `person_id` order.
- `world/models.py::StaffTask` has a unique `(run, code)` constraint and an owner/status consistency check. The owner field is one-to-one, so one person cannot own two tasks; task-row locking and the run-scoped boundary transaction serialize same-boundary claims.
- Existing coverage includes a one-worker stale category choice when its only candidate becomes complete (`world/test_services.py::test_stale_direct_category_claim_applies_conflict_without_immediate_identical_refreeze`) and two direct-report acceptances competing for one task (`test_overlapping_category_acceptances_claim_one_task_and_close_the_loser`). Neither directly covers two workers holding the same two-task direct-choice snapshot, one candidate becoming stale, and both applying in one boundary.

The main delta since the previous `cbc036b8` review includes Stage 3 PR #194, which added typed notice-belief projection through `world/rules.py::build_packet`, `world/services.py::freeze_decisions` and related projection helpers. A function-level diff confirms that it did not change `build_options`, `_select_room_cleaning_task` or `_apply_boundary`; this does not remove the future integration gate.

The Session Manager's current handoff confirms Stage 2's 02k shift-aware sleep-duration implementation is active in shared `world/rules.py` and `world/services.py` seams. The dashboard-listed Stage 2 owner card is stale, so it is not used here to claim a current branch, head or dirty-file list. Stage 4 source implementation must wait until Stage 2's interface and source changes settle and merge, then refresh and inspect the exact integrated diff for the Stage 4 functions and task-claim coverage.

Stage 3 PR #200, head `93456aeca8e92de4bd7ac4c41d59d22346bf92ed` on base `main@5aa94a23ad34f7b6bae4667238a30249ff81adcd`, remains open and draft. It is a plan-only explicit notice-read observation proposal, not source implementation. Since its future observation contract may affect packet and service seams in shared files, Stage 4 source implementation must also wait until that interface is settled or Stage 3 confirms the relevant functions are disjoint. Before implementation, refresh the plan to exact current main and obtain another exact-head JIT review. If either stage changes `build_options`, `_select_room_cleaning_task`, `_apply_boundary`, their packet contracts or task-claim tests, revise this plan before code.

## Falsifiable study case

Use one deterministic, isolated service fixture with two eligible housekeepers and exactly two available, known, reachable guest-room cleaning tasks. Freeze both worker packets before applying either choice and verify each category option contains the same two task IDs and exposes no concrete room identity to the provider. Set both saved answers to the category option. Apply the one boundary once. In stable `person_id` order, the first worker should claim the first target ordered by target-location code then task code. The second worker's already-frozen candidate list still contains both tasks, but revalidation must see that the first target is now claimed and select the remaining available task.

Acceptance evidence:

1. Both workers claim different tasks from the same frozen two-task list; neither task has more than one owner or active work activity.
2. The second worker's persisted acceptance causally identifies the second stable eligible target, rather than failing on the now-claimed first target or choosing a new task outside the frozen list.
3. Reversing task fixture insertion order while keeping the two people and their persisted IDs unchanged produces the same task assignment. If it does not, report the ordering dependency; do not silently add a new ordering rule in this study.
4. Applying the already-applied boundary cannot create a second claim or activity.
5. The behavioral assertion fails under a mutation that lets `_select_room_cleaning_task` return an already-claimed candidate without trying the remaining candidate; final claim revalidation would then reject the stale target and the second worker would not claim the remaining task. Restore production behavior afterward. This single-transaction case does not establish that removing `select_for_update()` would change behavior; it must not be presented as a concurrent-transaction lock test. Do not use source-text or code-shape assertions.

The study proves same-boundary serialized claim behavior and duplicate prevention, not simultaneous multi-process API contention or the necessity of each row lock. A separate true concurrent transaction stress test is out of scope unless exact code review shows the run/boundary/task locks do not cover this path.

## Comparison and measurements

Record the current category option count and serialized packet bytes, task assignments, claims and activities, causal task IDs, query count/time if readily measured, and each worker-facing reason. A hypothetical concrete-target packet can be described analytically as presenting one choice per concrete task, but it is not an executable control arm or evidence about provider preference because production has no such adapter. Do not infer preference quality from one selected room.

Decision rule: retain the existing category plus deterministic claim if both frozen acceptances bind to the two currently eligible tasks in stable order and each outcome is explainable. Recommend further design only if the stale target causes a lost eligible task, duplicate ownership/activity, unexplained outcome, unstable order, privacy leak, or a material packet/interaction cost visible in the fixture. This plan does not preselect a capability-discovery architecture.

## Validation and stop conditions

- Before any implementation, refresh this plan to the post-Stage3 main head and obtain independent exact-head review.
- For an implementation handoff, add only behavior coverage for the identified direct category-claim gap; retain existing offer and stale-choice coverage. Demonstrate that the new stale-target assertion fails when current status/owner revalidation is deliberately removed, then restore it. Do not claim this fixture proves row-lock necessity. Run only the focused service/rules suites and required repository checks for the eventual source PR.
- Stop and return to the manager if Stage3 changes a shared claim interface, current code already proves the exact acceptance case with equivalent coverage, or the realistic stale transition cannot be represented without changing unrelated simulation state.
- No DB/API/run/provider/model calls, test execution, or resource cleanup in this plan-only assignment.

## References

- [Stage 4 roadmap row](../../../docs/v2/roadmap.md)
- [Action selection candidate C](../../../docs/v2/spatial-interaction-and-action-selection.md#c-purpose-affordances-and-work-selection)
- [Feature map, housekeeping and room access](../../../docs/v2/feature-map.md)
- [V2 simulation invariants](../../../docs/v2/simulation-invariants.md)
- [ADR-0010, shared staff tasks and housekeeping entry](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md)
- [ADR-0040, category-level housekeeping work](../../../docs/decisions/0040-category-level-housekeeping-work.md)
- [7b.1 housekeeping work selection JIT](./07b1-housekeeping-work-selection.md)
