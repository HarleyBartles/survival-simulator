# JIT plan: refresh accommodation branch after v2 PR #91

**Status:** Refresh merged, revalidated and independently reviewed. Stage 6a remains a separate draft with semantic-evaluation work open. This is a branch-history and compatibility refresh, not a new accommodation behavior slice.

**Base:** `codex/hotel-accommodation-coverage` at `f82f05f` (PR #89). The branch's recorded v2 source is `0d8a806`; the current v2 integration head is `1ef6411` (PR #91).

**Scope:** Merge the exact current v2 head into the accommodation side branch, preserve accommodation work, verify the expired-offer fix and the notice-task lifecycle together, and update branch-local records to the fetched source. No simulation runs or stored run data are to be cleared or migrated.

**Design authority:** [Hotel accommodation, sleep and management coverage](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [accommodation roadmap](../../roadmaps/version-two/roadmap.md), [v2 simulation invariants](../../../docs/v2/simulation-invariants.md), and accepted staff-task decisions ADR-0010, ADR-0015 and ADR-0030.

## Observed upstream change and reconciliation seam

PR #91 changes `world/services.py` so an offered meal task that expires after its demand disappears clears `offered_by`, `offered_to` and `offer_expires_at` in the same persisted transition to `expired`. Its MySQL-backed test proves the boundary commits, records a task-unavailable conflict and creates no meal activity or preparation. PR #91 also updates the v2 roadmap and feature map and adds its execution plan. The accommodation branch has independent shared-task and notice-task lifecycle behavior in the same service module; keep those semantics and the existing offer field invariant. The v2 change adds no migration, ruleset change, or ADR requirement.

## Execution

1. [x] Merge only fetched v2 head `1ef6411` into this branch. The merge commit is `e30e188`; the merge was clean and retained the room inventory, guest sleep, and meal-slot histories. PR #91 changed only the v2 plan, roadmap, feature map, `world/services.py` and `world/test_staff_offers.py`; it did not touch accommodation scenario/bootstrap code or migrations.
2. [x] Review migration graph and ruleset identity. The accommodation merge migration `0035_merge_accommodation_and_meal_slots` still depends on both `0031_location_sleeping_capacity_and_more` and v2 `0034_retire_meal_batches`; PR #91 adds no migration. The combined ruleset remains `storm-hotel-bootstrap-v16`. `makemigrations --check --dry-run` reported no changes.
3. [x] Run `python manage.py test world.test_staff_offers world.test_room_inventory world.test_engine world.test_rules world.test_services` against Django's disposable MySQL test database; 224 tests passed in 63.148 seconds. The focused new expiry test failed under a mutation that saved only `status`, with MySQL constraint `staff_task_offer_fields_match_status` violated; after restoring the atomic reservation-field clears, the same test passed. The test database was destroyed normally. No shared application database or existing simulation run was used. PR #88's notice code is not part of this refresh base; after this refresh lands, its separate rebase step must rerun the focused notice communication, rules and API suites from the Stage 6a JIT plan.
4. [x] Run `python manage.py check` (no issues), `python manage.py makemigrations --check --dry-run` (no changes) and `git diff --check` (clean). Inspect the full diff: apart from this plan/roadmap update, it is exactly the files in fetched PR #91. No conflict resolution or accommodation code changes were needed.
5. [x] Update the accommodation roadmap's source commit and refresh note.
6. [x] Obtain fresh independent review of PR #92 at `471e772`; no actionable findings. GitHub reported no checks, no branch protection or repository rulesets were configured, and the PR was clean. Mark PR #92 ready and merge it to `codex/hotel-accommodation-coverage` at merge commit `5b3c1ef`.
7. [x] Rebase the active Stage 6a branch from `31ed143` onto side-branch head `5b3c1ef`. The documentation roadmap needed reconciliation; the `world/services.py` update applied without conflict. The refreshed combined communication, engine, rules, API, bootstrap, room, service, decision and staff-offer suite passed 356 tests in 148.681 seconds on a disposable MySQL test database, which was destroyed normally. `manage.py check`, `makemigrations --check --dry-run` and `git diff --check` also passed.
8. [x] Obtain fresh independent review of rebased Stage 6a PR #88 head `96206aa`; no actionable findings. Update its PR and roadmap to record the review. Keep Stage 6a draft while its separate semantic-evaluation tasks remain open.

## Acceptance evidence

- The accommodation side branch contains all commits from v2 `1ef6411` plus its prior room inventory, guest sleep, and Stage 6a work.
- The PR #91 expired-offer regression test and the accommodation notice-task behavior both pass on an isolated disposable MySQL service.
- Migration graph is valid and `makemigrations --check --dry-run`, `manage.py check` and `git diff --check` pass.
- No shared or existing simulation run was reset, migrated or modified.
- Roadmap and feature-map claims match the merged code and refreshed upstream base. The refresh PR has fresh independent review and accurately reported required-check state.
