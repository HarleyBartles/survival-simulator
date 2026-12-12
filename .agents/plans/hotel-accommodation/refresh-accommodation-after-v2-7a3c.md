# JIT plan: refresh accommodation branch after v2 meal-slot merge

**State:** completed by PR #89 and merged to `codex/hotel-accommodation-coverage` at `f82f05f`; the active notice feature branch has been rebased onto that merge.
**Accommodation base:** `a1f27e0` (PR #86).
**Current v2 source:** `0d8a806` (PR #87, `Model independent meal preparation slots`).
**New upstream history:** four PR #87 commits plus merge commit `0d8a806`, five commits after the side branch's recorded v2 base `95a2ae6`.
**Active feature:** `codex/management-notice-injected-report`, draft PR #88. Preserve its code and evidence on its own branch. The main checkout and shared runs remain untouched.

## Why refresh now

The user's coordination rule is to bring in v2 roadmap work when it merges. PR #87 has merged, along with follow-up fixes `6ab11ee` and `af64056`. It changes meal request capacity, cook-slot allocation, bootstrap, event scheduling, UI inspection and the model/migration graph. The accommodation branch predates this work. Continuing on top of its stale shared files could discard v2 behavior or make the eventual v2 integration conflict larger.

The refresh is a history/code reconciliation task, not a new accommodation behavior slice. It must preserve the already reviewed accommodation additions from PRs #83/#84 and the Stage 6a prototype while retaining the new v2 meal-slot behavior. Do not claim that PR #87 supplies the reception request/service stage; Stage 2 staff accommodation and reception remains blocked until v2 7b or an explicitly reconciled precursor is available.

## Known collision surface

- Shared behavior files: `world/bootstrap.py`, `codex.py`, `decision.py`, `engine.py`, `models.py`, `rules.py`, `scenario.py`, `scenario_contract.py`, `services.py`, `views.py`.
- Shared tests: `world/test_api.py`, `test_bootstrap.py`, `test_engine.py`, `test_rules.py`, staff fixtures/offers.
- Accommodation-only additions to preserve: `world/room_inventory.py`, `world/room_use.py`, `world/test_room_inventory.py`, accommodation docs/design/roadmap, and guest sleep behavior.
- Migration heads collide numerically but have distinct names: accommodation `0031_location_sleeping_capacity_and_more`; v2 `0031_staff_task_meal_service_location`, `0032_meal_batch_policy_and_portion_cap`, `0033_meal_preparation_slots`, and `0034_retire_meal_batches`. Preserve existing migration files and add an explicit forward merge node after both current heads; do not rewrite applied history or clear stored runs. The separate PR #88 feature branch carried `0032_guest_notice_task_choice`; the rebased PR #88 now joins it with `0035_merge_accommodation_and_meal_slots` through `0036_merge_notice_and_accommodation_meal_slots`; do not rewrite either parent migration.
- ADR identifiers collide: accommodation ADRs 0032 (assigned-bedroom personal use) and 0033 (seeded guest sleep) overlap accepted v2 meal ADRs 0032-0034. Preserve the accepted accommodation decisions and reasoning, renumber the not-yet-integrated accommodation ADRs as 0035 and 0036, and update the ADR index and every backlink. Do not duplicate IDs or rewrite the meal ADR decisions.
- Keep the PR #88 hosted-Qwen generation change scoped to notice generation. The notice-choice migration remains a separate parent leaf and is joined through `0036`; neither historical migration was rewritten.

## Execution and exit criteria

- [x] Merge the exact fetched v2 commit `0d8a806` into this branch; do not fast-forward or edit the v2 checkout.
- [x] Resolve each shared-file conflict by tracing both branches' causal behavior and tests. Preserve room inventory/assignment, guest sleep, accommodation inspection, and active meal-slot semantics including paused work, handover, bootstrap and UI fields.
- [x] Preserve both current migration branches and add merge migration `0035` depending on v2 `0034_retire_meal_batches` and accommodation `0031_location_sleeping_capacity_and_more`. Confirm one migration leaf and `makemigrations --check --dry-run` cleanly.
- [x] Refresh design, roadmap, feature map, ADR references and the affected v2 roadmap paragraph to current behavior. Renumber the side-branch ADRs without changing decision content. Do not make an ADR decision merely because code files conflict; identify whether the accepted accommodation architecture changes.
- [x] Run focused migration and behavioral tests on a newly created disposable MySQL service. Include room assignment, sleep, meal-slot allocation/restart, paused handover/bootstrap, and current accommodation API checks. Preserve all existing simulation databases/runs.
- [x] Obtain a fresh independent review of the merged result. No GitHub checks were configured for draft PR #89; local validation and review were green. Merge PR #89 into `codex/hotel-accommodation-coverage` and confirm the side-branch head.
- [x] Rebase `codex/management-notice-injected-report` onto PR #89, reconcile the migration leaves with `0036`, run the combined focused suite and obtain a fresh independent review of the resulting PR #88 head. PR #88 remains draft pending human semantic labels; GitHub reports no checks.

**Stop conditions:** stop and document a specific blocker if the merge cannot retain both systems without a behavior or data-loss decision, if migration history has been applied outside disposable test DBs in a conflicting form, or if an upstream requirement makes Stage 6a incompatible. Do not resolve such a decision by deleting accommodation work or resetting runs.


## Execution evidence, 12 December 2026

- The merge worktree is based on side-branch head `a1f27e0`; `origin/codex/version-2-simpy` fetched at `0d8a806`. Shared behavior conflicts were reconciled while retaining both the room-allocation seed and meal-slot/preparation settings in frozen decisions. The combined bootstrap ruleset advances to v16.
- Migration `0035_merge_accommodation_and_meal_slots` joins the accommodation `0031_location_sleeping_capacity_and_more` and v2 `0034_retire_meal_batches` leaves. A fresh disposable MySQL test database applied both histories; `showmigrations --plan` confirmed the merge node, `makemigrations --check --dry-run` reported no changes, and `manage.py check` found no issues.
- The focused accommodation/bootstrap/engine/rules/services/meal-capacity/API suite passed 267 tests in 92.823 seconds on a new MySQL container. A new frozen-packet assertion for seeded guest sleep passed. Mutating the packet path to use seed 0 made that assertion fail (24,059 versus 27,303 seconds); the production code was restored. Existing service and meal-slot tests also ran in the 267-test pass.
- ADRs 0032/0033 from the accommodation branch were renumbered to 0035/0036 to preserve the merged meal ADR sequence. Design, feature map, v2 roadmap context and accommodation JIT references were refreshed.
- PR #89 merged to the accommodation side branch at `f82f05f`. PR #88 was rebased and pushed at `abdc02a`; its 351-test combined suite, migration application, Django checks, diff check and fresh independent review passed. Human semantic adjudication remains open; PR #88 is still draft and has no GitHub checks. Existing user databases/runs were not used or changed.
