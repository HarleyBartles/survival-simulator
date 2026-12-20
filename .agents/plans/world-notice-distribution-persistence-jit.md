# Manager notice distribution persistence extraction JIT

Status: exact-plan review PASS at owner HEAD `6a396a4368216598f53488a5229cba837ab8e1cc`, based on exact current main `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c` plus the preserved physical-candidate and notice-exposure batches. The first review identified an uncovered partial-post conflict branch; the revised negative-test requirement was separately reviewed and passed. Refresh this JIT to the current PR #357 head and obtain a fresh exact-base review before source edits.

## Scope

Move only `world.services._persist_manager_notice_distributions` into `world/notices/distributions.py`, within the existing single `world` Django app. Keep the service name and signature as a compatibility wrapper, preserve both call paths and their current outer Run-owned transaction/fence/revision behavior, and keep `world/notices/__init__.py` inert. Do not move notice generation, distribution decision composition, typed notice observation/Evidence, candidate persistence, Run lock/UoW ownership, event sequence allocation or command completion.

## Exact source and transaction map

At the stated owner HEAD, `_persist_manager_notice_distributions` is at `world/services.py:4466-4533`. It receives the caller-locked Run, prepared distribution payloads and the caller's location map. For each distribution it locks the applied `DecisionRequest` and its `person`/`boundary`, revalidates the frozen `NoticeDistributionOption`, locks the source stockout-report event, verifies the exact source sequence/kind/reporter, and locks any existing posts. A complete matching post set is treated as an idempotent replay and creates no new events or posts; partial/conflicting state raises a typed `DecisionError`. A new distribution writes one sequenced `BOARD_POSTED` `WorldEvent` per selected board (causal source event and decision preserved; generated private text and phrase ids stay out of public event payload), then writes the corresponding private `NoticeBoardPost` and returns only newly created post objects.

The helper does not open a transaction, lock the Run, increment revision, perform provider work, reconcile a runtime lease or complete a command. Those obligations remain with the callers:

- `advance_run` calls it at `world/services.py:5068` after event-row and physical-candidate persistence, inside the existing Run-locked `transaction.atomic`. It then records typed notice observations, records notice-exposure candidates and finishes later staff-room outcomes. Keep this call order unchanged.
- The no-future-work branch calls `complete_advance_when_no_future_work` at `world/services.py:4900`; it supplies the service helper at line 4908 as a callback. `world/runtime/advance_completion.py` invokes that callback after Run UoW revision/fence validation and before observation recording, pending-boundary handling, status/revision persistence and command completion. Preserve this separate atomic boundary, callback injection, and order.

The service wrapper must pass the live `DecisionRequest`, `WorldEvent`, and `NoticeBoardPost` model bindings to retain service-level patchability. The new module must not import `world.services`. Keep decision/notice contract types and immutable board definitions at their current owners unless exact review finds a cycle; do not move their catalogs as part of this persistence slice. Continue passing `locations_by_code` explicitly so no query ownership moves.

Session 4's current history/API cohort is separately bounded to the person-detail route/projection and package-local tests. Its only shared `world.services` touchpoint is the compatibility import for `serialize_person`; it does not claim this helper, either caller, or `world/test_notice_distribution.py`. Place this wrapper/import in a distinct block and leave Session 4's compatibility import hunk intact.

## Existing behavior evidence

`world/test_notice_distribution.py::ManagerNoticeDistributionTests` includes the end-to-end paths:

- `test_manager_distribution_persists_exact_board_set_and_private_text` checks multiple selected boards, source identity, causal event reference, public payload privacy, private post text, observation and read-option behavior.
- `test_manager_distribution_persists_when_advance_has_no_future_work` checks the separate completion path, Run completion, persisted post/event linkage and causal observation.
- `test_real_advance_persists_public_passage_and_projects_exact_post_to_its_owner` exercises a normal real advance and the resulting causal notice observation.

Retain these tests unchanged. Add one negative behavior test in `ManagerNoticeDistributionTests` that constructs an applied two-board manager choice, persists only one matching `NoticeBoardPost`, and invokes the persistence helper with the complete prepared distribution. Assert it raises `DecisionError` with code `notice_post_conflict`, creates no missing second post/event, and leaves the existing partial row intact. This covers the real uncovered partial-post branch. Prove the test fails when the exact guard that rejects an incomplete existing board set is removed, restore the guard, and rerun the test green. No import-shape or code-shape test is warranted.

## Validation and boundaries

After fresh plan PASS, extract only this helper and wrapper. Run the three named manager-notice tests plus the new partial-post negative test, Django checks, compile validation for touched modules and `git diff --check`; obtain fresh exact-source review. Preserve event order, source/decision causality, returned-created-post semantics, idempotent complete-set replay, conflict errors, private text storage and both call-time service paths. If either caller requires changing, or the helper cannot be moved without changing transaction, locking, revision, fencing, event, replay or command semantics, stop and refresh the plan with the concrete evidence before widening scope. Do not alter schema/API or call providers, and do not create a separate PR; hand reviewed owner commits to the manager-owned PR #357 branch.
