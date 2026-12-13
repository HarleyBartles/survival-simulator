# JIT: Persist same-boundary restaurant table handoffs

Simulation behavior baseline: `main@c219fc532f5de5075a914820e3d20c9c39133a92` (PR #112's option-assembly fix plus the prior table-aware seating implementation). Prepare this plan on `codex/fix-same-time-restaurant-table-reuse` before editing behavior. The isolated proof run is pinned to code-equivalent `e182554`; do not modify its worktree or database.

## Trigger and observed failure

Run 4, seed `846320136`, database Run ID 1, was paused at simulation time `66300` after an `advance` returned HTTP 500. MySQL reported duplicate active claim `run=1, table-001` for `unique_active_run_restaurant_table_claim`. The API traceback identifies `world/services.py` at the `RestaurantTableClaim.objects.get_or_create()` call in order persistence. The failing boundary rolled back: persisted run time/revision stayed at `66300`/`451`; latest applied boundary is 153 and there are no pending decisions. The proof is failed/incomplete and preserved, not resumable as the acceptance run.

A read-only audit shows both configured restaurant tables are active claims for one ready meal each. The failed boundary result was rolled back, so its exact event pair is not retained. However, the engine already has a focused reconstructed-SimPy case proving that when a seated diner completes at the same logical time as a queued diner is assigned that table, it emits `meal_table_released` before the next `meal_order_placed`. The persistence path currently inserts new `MealRequest` and active table claims before it releases claims for completed ready meals. Together, the traceback, saved state and existing engine case strongly support a same-boundary reuse: a new cohort attempts to insert the same active table key while the prior cohort still owns it, and the database rejects the entire boundary. This is a persistence phase-order gap, not provider repetition or a repeated decision packet.

## Goal and scope

Persist a completed cohort's table release before committing a same-boundary order that reuses that table. Keep the release and replacement claim in the existing atomic boundary transaction. Maintain the physical table uniqueness constraint, table capacity and FIFO assignment from SimPy, shared-cohort semantics, event provenance, and rollback on genuinely conflicting claims. Do not suppress errors, relax uniqueness, change seating policy, or repair the preserved Run 4 database.

## Causal path

A diner already has a durable ready meal and active table claim. A waiting diner has an engine seat request but no order or table claim. SimPy completes the existing eating activity, releases its table, and gives that token to the waiting diner at the same simulated time. The engine emits the completion/release before the new order. Persistence must release the prior durable claim, then persist the new order and claim, all at that same simulated time and boundary. No provider choice or new wakeup is involved.

## Failure-first behavior test

Add a database-backed test in `MealServicePersistenceTests` using the real `advance_run` and SimPy path. Arrange a single configured table, one ready seated diner with an active claim, and one already-waiting diner with no meal request. Make the seated activity finish at the same boundary where the waiting diner receives the table. Assert the boundary commits without `IntegrityError`, the first meal completes, the old claim is released, the waiting diner's order points to a new active claim for that table, and exactly one active claim exists for the table. Before the fix, run this focused test and capture the uniqueness failure. This fills the gap left by the current engine-only same-boundary handoff test, which does not exercise persistent claim ordering.

## Implementation and verification

1. Add the failure-first persistence regression and verify it fails against baseline for the duplicate active table claim.
2. Change only the boundary persistence phase ordering needed to release completed table claims before inserting new claims. Preserve the shared-cohort remaining-order check; release only after all applicable cohort meals are complete.
3. Rerun the new failure-first test and the focused restaurant table/service tests. Verify table release and new order retain the same simulation timestamp and causal event links, active table constraints remain enforced, and rollback/party cohort behavior still works.
4. Run the repository pre-commit gate on commit as prescribed. Do not add or run broad suites unrelated to the affected persistence path.
5. Update the feature map and Stage 7a.3d disposition to identify and resolve this same-boundary persistence defect. Update the 24-hour proof JIT with Run 4's exact stop point and cause, and require a fresh isolated run/database after merge. Preserve all previous run databases and artifacts.
6. Publish a draft PR to `main`, obtain fresh independent exact-head review and required checks, then merge only when review is green. GitHub currently reports no configured required checks; verify current PR state at publication.

## Exclusions and next gate

Do not resume or mutate Run 4 after this confirmed engine/persistence failure. The next end-to-end proof must use a new isolated database, container project, seed and run ID, with a refreshed/reviewed JIT and provider lease. Continue monitoring exact same-owner/same-time packets, engine outcomes, resource claims, provider fallback, and plausible service flow. Complete the separate scripted Django restart/recovery fixture only after the full-day run has settled or been explicitly adjudicated.

## Status

- [x] Reproduce on isolated Run 4 and pause/preserve it.
- [x] Read-only traceback and saved-state audit identify same-boundary table reuse at the persistence claim insert.
- [x] Independent review of this JIT (PASS; exact-main review notes failed-boundary SimPy events were rolled back, so the exact handoff is a supported reconstruction, not retained raw evidence).
- [x] Failure-first database test added; baseline failed at `advance_run` with duplicate active-table entry `2-table-001`, matching Run4's key.
- [x] Persistence now releases completed cohort claims before same-boundary new claims; the new real-engine/database regression and reconstructed-SimPy handoff test pass. The focused `MealServicePersistenceTests` plus `world.test_restaurant_tables` set passed 28 tests.
- [x] Fresh exact-head independent review PASS against main@c219fc5; no blocking findings.
- [ ] Reviewed PR into `main` and roadmap/proof-plan refresh.
- [ ] New isolated full-day proof and separate restart/recovery check.

