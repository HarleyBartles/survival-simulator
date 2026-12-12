# JIT fix: expire an unavailable offered meal task atomically

**Status:** Ready to execute as a narrow prerequisite to closing Stage 7a.3c.

**Base:** `codex/version-2-simpy` at `0d8a806`, refreshed 12 December 2026. The observed failing boundary is preserved in disposable local Run 215 on the throughput-evaluation checkout; do not alter it while using it to diagnose recovery.

**Scope:** Fix the offered kitchen-task acceptance path that expires work after its meal demand disappears. Preserve the task-offer status/field constraint and the boundary transaction. Do not redesign staff duties, change task eligibility, add migrations, or alter simulation policy.

## Evidence and cause

A full-day scripted 100-person, 3-slot candidate run failed at Day 2 15:14:55 while applying an accepted offer for `kitchen_preparation:000078`. The task was still `offered`, reserved for `staff-cook-1`, and linked to the staff room; there were no pending meal orders. `_apply_boundary` at `world/services.py` marked the task `expired` but saved only `status`. MySQL rejected the update because `staff_task_offer_fields_match_status` requires `offered_by`, `offered_to` and `offer_expires_at` to be cleared for an expired task. The enclosing transaction rolled back. Run 215 remains at its frozen boundary; its partial observations are diagnostic only, not a full-day result.

## Work plan

1. [x] Add a focused service test for an offered kitchen task whose pending meal is cancelled before the recipient accepts. The unmodified code failed on MySQL with constraint `staff_task_offer_fields_match_status`, reproducing the production boundary failure.
2. [x] Clear `offered_by`, `offered_to` and `offer_expires_at` in the same save that transitions the offered task to `expired`. Keep the conflict event and stale-state retry in the same existing transaction. The focused test now passes and verifies the boundary is applied, the conflict is recorded, reservation fields are null, and no kitchen activity/preparation was created.
3. [x] Rerun the focused negative test and relevant suites on MySQL. The focused test passes; `world.test_staff_offers` plus `MealServicePersistenceTests` pass (39 tests). Django system checks pass during the test run.
4. [x] Update the Stage 7a.3c roadmap to link this finite blocker and explain that partial Run 215 is excluded. No ADR or migration is needed: the fix enforces the existing accepted persistence invariant.
5. [ ] Commit, raise a PR into `codex/version-2-simpy`, obtain a fresh green exact-head review, merge, and fast-forward the integration checkout.

## Exit condition

The reproduced accepted-offer/no-demand boundary commits once with the task expired and offer reservation fields cleared, a conflict is recorded, no kitchen activity or preparation is created, and the enclosing state is valid under the MySQL constraint. A fresh review and green checks pass. The partial profiler run remains excluded; repeat it from a new full-day run after merge.
