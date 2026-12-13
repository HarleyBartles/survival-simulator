# Stage 7 JIT: keep runs alive after quiet progress

**Implementation base:** `main@7cfb758643964f5c8ee24f0651f9d106c605e974`.

**Goal:** Prevent a run from becoming complete merely because one engine advance emitted no event and created no decision boundary when the engine reported that future work remains.

## Evidence and diagnosis

The read-only current-main profile in `.agents/plans/version-two/07e-stage7-current-main-profile.md` was executed at code revision `c5042af57691405f43b9237753a85a11eadae837`, based on `main@2195b3e0cc64a179a4e17dd60c4f5422b43ebfa1`. Its first 100-person scripted profile created Run 212 and stopped at simulation time 65,963, 1,163 seconds after the 18:00 bootstrap handoff. The final advance moved from 65,962 to 65,963 with no events, no new boundary and `no_future_work=false`. The resulting run was `complete`, despite a read-only database audit showing 84 running activities with future due times and five `waiting_resource` meal activities. Two meal requests were ready and unserved. This profile is incomplete for its one-hour target and must not be counted as one-hour evidence.

In current source, `world.engine.advance_to_next_boundary` sets `no_future_work` only when the next logical event time is infinite. `world.services.advance_run` already completes the run on that explicit result. Later, `_apply_boundary` has a second completion rule: it marks the run complete when `result["events"]` is empty and `freeze_decisions` creates no boundary. That heuristic conflates a quiet progress interval with exhaustion. The saved run provides one concrete counterexample.

The Stage 3 route-baseline owner separately reported the same terminal pattern in its own unforced run: Run 1, seed `20261213`, source `2ac5872`, status `complete` at simulation time `65,583` / revision `212` with 141 activities, before route SQL was collected. The Stage 3 owner says the run is preserved, with no resume or retry. Stage 7 did not access that database or independently audit its rows; this is a coordinated owner report, not a second measured performance sample. It means the route baseline needs a new run after this completion fix is merged and the Stage 3 JIT is refreshed/reviewed.

## Behavioral contract

- The engine's explicit `no_future_work=true` result remains the signal for exhaustion; retain its existing complete-state handling and unresolved-boundary check.
- If `no_future_work` is false, an advance that emits no event and creates no decision still persists the engine's returned state/time and leaves the run running. Event count and decision count alone do not establish that future work is absent.
- Do not change SimPy ordering, activity timing, decision eligibility, provider behavior, event contents, or any other run lifecycle transition in this slice.
- Preserve the saved Run 212 and its output. Do not resume it or repair its persisted terminal status.

## Planned source and falsifiable coverage

Inspect current main at the exact base before editing. Keep implementation localized to the final completion fallback in `world/services.py::_apply_boundary`. Add the quiet-progress service-path test to `world/test_api.py` to avoid Stage 2's active `world/test_services.py` edits; preserve its existing no-future service coverage in `world/test_services.py`.

Add a test that exercises `advance_run` with a persisted active, future-due activity and an engine result that advances logical time while returning no events, `no_future_work=false` and no new decision boundary. Assert that simulation time and active activity state persist and the run remains `RUNNING`. The current fallback must make this test fail. Prefer the existing real service path and a constrained engine-result seam; do not replace the behavior assertion with a static source-shape check.

Retain the existing `test_run_is_marked_complete_when_no_future_work_remains` service-level check in `world/test_services.py`; it proves an explicit `no_future_work=true` result still transitions the run to `COMPLETE`.

Perform the repository's required negative mutation proof: restore the old empty-events/no-boundary completion behavior and confirm the quiet-progress test fails for the intended reason, then restore the fix. Use the isolated worktree test database only; do not touch Run 212's data.

## Coordination, isolation and validation

- Stage 2's voluntary room-release implementation is merged in PR #160 at the implementation base. Its `_person_state` and release-choice branch of `_apply_boundary` are retained; this fix only removes the independent tail completion heuristic.
- Stage 1 has no current source edit in this branch, but its paused dinner evidence is pinned to a separate source head. Notify it that the behavior fix changes run-completion semantics and require its owner to refresh/review before any later study run.
- Stage 3's route baseline uses a separate worktree, database and provider. Its owner reported the same early-completion pattern above and will refresh/review its JIT and use a new run only after this fix is merged. This slice is provider-free and touches no route, exposure or event-history contract; do not inspect or mutate Stage 3's run/database.
- Own worktree/project: `Z:\_agent-worktrees\survival-simulator\codex\stage7-bounded-person-history`; Compose project `survival-simulator-wt-b5f5b37a4b94b293`; database `survival_simulator_wt_b5f5b37a4b94b293`; MySQL port `55541`. Keep Run 212, its output and this isolated database intact through review and replacement-profile planning. Do not clean, migrate other databases, or use local/hosted providers.
- Run focused service coverage and the specified mutation proof on the isolated test database, plus `git diff --check` and `py_compile` for changed Python files. No schema migration is expected. Do not run the full suite unless the repository hook requires it.
- Obtain fresh independent exact-head review and required checks before merging a focused PR into `main`. The four remaining profiles are still required to complete the planned measurement, but do not start them in this PR. After merge, refresh `.agents/plans/version-two/07e-stage7-current-main-profile.md` to the merged source head, obtain fresh exact-plan review, and only then create replacement runs in new empty output paths; leave Run 212 untouched.

## Exit

The fix is accepted only when both lifecycle tests pass, the negative mutation proof fails as expected, and exact-head review confirms the change preserves explicit no-future completion while allowing quiet logical progress to continue. The Stage 7 profile is not complete until replacement runs provide the planned coverage or are honestly reported incomplete. No snapshot, delta, worker, index, concurrency or performance threshold decision is made here.
