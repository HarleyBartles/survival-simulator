# Housekeeping behavior test organization JIT

## Status and exact base

This test-only organization refresh starts from exact current main `24f22bd1ce7190bb258e6068c2951d96e681beec` in isolated branch `codex/housekeeping-test-organization-24f`. Commit `6fdd20156bdad503a0c5e83903a39b048a75e84b` is only a source candidate. The refresh preserves the upstream room-visit runtime reconstruction helper/test and the renamed reconstructed-cleaning test already present at 24f. It changes no production behavior and adds no tests beyond the upstream coverage already in 24f.

## Source map and scope

The selected demand and room-visit behavior methods are embedded in the mixed `world/test_services.py::StaffWorkOpportunityTests`. Move them into `world/housekeeping/tests/` modules by behavior while leaving unrelated staff, kitchen and reception tests in the legacy module:

- `test_demand_lifecycle.py::HousekeepingDemandLifecycleTests` owns the six existing demand lifecycle tests: off-shift volunteering, overdue-room priority, deterministic daily task creation, stale same-tick history ordering, idempotent daily replacement, and replacement cancellation of pending offers/visits.
- `test_room_visit_lifecycle.py::HousekeepingRoomVisitLifecycleTests` owns all fourteen existing room-visit tests, including `test_reconstructed_runtime_expires_pending_room_visit_once` and `test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once`. Its `_expired_room_visit` helper retains the current `reconstruct_runtime=False` option and real-runtime path from 24f.
- Keep `test_room_visit_knock_records_the_interrupted_guest_experience_before_freezing_response` under `PersonalActivityExperienceTests`, since its contract is owner-only activity experience.

No behavior assertions are authored in this refresh. The two newly visible runtime-reconstruction behaviors are already in main@24f and must remain discoverable exactly once after the move.

## Fixtures, imports and compatibility

Keep `world/housekeeping/tests/fixtures.py` and `__init__.py`. The fixture module owns the copied `create_run` wrapper, `_add_room_cleaning_fixture`, and `HousekeepingTestFixtureMixin._rewind_fixture_run`. Preserve their bodies against exact base 24f. `world/test_services.py` imports `create_run` and `_add_room_cleaning_fixture` back under the original names for remaining callers.

Both new classes retain the `world.test_staff_fixtures.LegacyJointChoiceServiceTests` base and shared fixture mixin. Preserve patch lookup strings such as `world.services.freeze_decisions`; do not retarget patches to package-local imports. Move `_expired_room_visit` with the room-visit tests, preserving the new runtime reconstruction option and behavior.

Refresh these three child-plan test references to the current package/module/method names:

- `.agents/plans/room-visit-read-projection-domain-jit.md` points latest-outcome coverage at `test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once`.
- `.agents/plans/world-services-housekeeping-boundary-events-jit.md` uses the package-owned room-visit paths and records both reconstructed-runtime cases.
- `.agents/plans/world-services-apply-boundary-audit-jit.md` points rollback coverage at `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events`.

Leave the manager-owned `.agents/plans/repository-source-decomposition-plan.md` and shared knot map untouched. Tell the manager its path references require their own reconciliation.

## Acceptance and validation

1. Compare AST dumps for all 20 moved test methods and four helpers (`_expired_room_visit`, `_rewind_fixture_run`, `create_run`, `_add_room_cleaning_fixture`) between exact base 24f and their new locations. Method bodies and helper behavior must match 24f, including the upstream runtime reconstruction parameter/test and renamed cleaning test.
2. Run actual Django discovery for `world.housekeeping.tests`; verify 20 selected methods are discovered once across the two behavior modules and no package-wide `world/housekeeping/tests.py` exists.
3. Run both moved modules, the remaining `StaffWorkOpportunityTests`, `PersonalActivityExperienceTests`, and adjacent staff-work/staff-offer suites. Run the full Django suite as required by the owner workflow.
4. Check imports, patch targets and all three child-plan references; run `git diff --check`; obtain fresh exact-plan and exact-diff reviews.

Do not change production behavior, schema, API, Run, provider/model behavior, shared runtime, or add any new test beyond coverage already present at exact main 24f. Use only the owner worktree's isolated test helper for database-backed checks, then verify exact cleanup.
