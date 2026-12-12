# JIT plan: refresh accommodation branch after v2 PR #91

**Status:** In progress. This is a branch-history and compatibility refresh, not a new accommodation behavior slice.

**Base:** `codex/hotel-accommodation-coverage` at `f82f05f` (PR #89). The branch's recorded v2 source is `0d8a806`; the current v2 integration head is `1ef6411` (PR #91).

**Scope:** Merge the exact current v2 head into the accommodation side branch, preserve accommodation work, verify the expired-offer fix and the notice-task lifecycle together, and update branch-local records to the fetched source. No simulation runs or stored run data are to be cleared or migrated.

**Design authority:** [Hotel accommodation, sleep and management coverage](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [accommodation roadmap](roadmap.md), [v2 simulation invariants](../../../docs/v2/simulation-invariants.md), and accepted staff-task decisions ADR-0010, ADR-0015 and ADR-0030.

## Observed upstream change and reconciliation seam

PR #91 changes `world/services.py` so an offered meal task that expires after its demand disappears clears `offered_by`, `offered_to` and `offer_expires_at` in the same persisted transition to `expired`. Its MySQL-backed test proves the boundary commits, records a task-unavailable conflict and creates no meal activity or preparation. PR #91 also updates the v2 roadmap and feature map and adds its execution plan. The accommodation branch has independent shared-task and notice-task lifecycle behavior in the same service module; keep those semantics and the existing offer field invariant. The v2 change adds no migration, ruleset change, or ADR requirement.

## Execution

1. [ ] Merge only fetched v2 head `1ef6411` into this branch. Review every conflict. Preserve accommodation room assignment, sleep, hotel notice-task ownership/replay, and v2 expired-offer cleanup; do not resolve by taking one branch's whole file.
2. [ ] Review the resulting graph, migration leaves and ruleset identities. Confirm the upstream change adds no migration and no accommodation migration is lost; run `python manage.py makemigrations --check --dry-run`.
3. [ ] Run `python manage.py test world.test_staff_offers world.test_room_inventory world.test_engine world.test_rules world.test_services` on the configured isolated disposable MySQL test service. PR #88's communication code is not part of this refresh base; after the refresh lands, its separate rebase step must rerun the focused notice communication, rules and API suites named by the Stage 6a JIT plan. Do not use or clear the shared application database or any existing run.
4. [ ] Run `python manage.py check` and `git diff --check`; record exact test counts, database isolation and any limits. Inspect the full diff for changes beyond the fetched v2 patch and needed merge resolution.
5. [ ] Update the accommodation roadmap's source commit and refresh note, then obtain fresh independent review of the exact refresh head. Open a PR into `codex/hotel-accommodation-coverage`; merge only after review is green and any required checks are green. If GitHub reports no checks, record that fact rather than describing checks as green.
6. [ ] Rebase the active Stage 6a feature branch onto the refreshed accommodation side-branch head. Re-resolve any `world/services.py` overlap, rerun its focused proof, and obtain fresh review before continuing the notice slice.

## Acceptance evidence

- The accommodation side branch contains all commits from v2 `1ef6411` plus its prior room inventory, guest sleep, and Stage 6a work.
- The PR #91 expired-offer regression test and the accommodation notice-task behavior both pass on an isolated disposable MySQL service.
- Migration graph is valid and `makemigrations --check --dry-run`, `manage.py check` and `git diff --check` pass.
- No shared or existing simulation run was reset, migrated or modified.
- Roadmap and feature-map claims match the merged code and refreshed upstream base. The refresh PR has fresh independent review and accurately reported required-check state.
