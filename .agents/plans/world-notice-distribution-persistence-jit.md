# Manager notice distribution persistence extraction JIT

Status: refreshed for rolling accumulation PR #357 at exact base `f264478468381c669d686a7a237c0d1cc3ad7966`; owner source head is `fd284f773c35ecc0e9eaebc56041074f487a1209`. The prior exact-plan review at owner HEAD `6a396a4368216598f53488a5229cba837ab8e1cc` identified an uncovered partial-post conflict branch; its revised negative-test requirement was separately reviewed and passed. Fresh independent exact-plan review PASS on base `f264478468381c669d686a7a237c0d1cc3ad7966` / pre-change owner HEAD `fd284f773c35ecc0e9eaebc56041074f487a1209`. The bounded extraction and partial-post conflict behavior test are implemented in the current owner diff; fresh exact-source review PASS on this corrected candidate.

## Scope

Move only `world.services._persist_manager_notice_distributions` into `world/notices/distributions.py`, within the existing single `world` Django app. Keep the service name and signature as a compatibility wrapper, preserve both call paths and their current outer Run-owned transaction/fence/revision behavior, and keep `world/notices/__init__.py` inert. Do not move notice generation, distribution decision composition, typed notice observation/Evidence, candidate persistence, Run lock/UoW ownership, event sequence allocation or command completion.

## Exact source and transaction map

At the stated owner base, `_persist_manager_notice_distributions` is at `world/services.py:4466-4533`. It receives the caller-locked Run, prepared distribution payloads and the caller's location map. For each distribution it locks the applied `DecisionRequest` and its `person`/`boundary`, revalidates the frozen `NoticeDistributionOption`, locks the source stockout-report event, verifies the exact source sequence/kind/reporter, and locks any existing posts. A complete matching post set is treated as an idempotent replay and creates no new events or posts; partial/conflicting state raises a typed `DecisionError`. A new distribution writes one sequenced `BOARD_POSTED` `WorldEvent` per selected board (causal source event and decision preserved; generated private text and phrase ids stay out of public event payload), then writes the corresponding private `NoticeBoardPost` and returns only newly created post objects.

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

The existing end-to-end tests remain unchanged. Added one negative behavior test in `ManagerNoticeDistributionTests` that constructs an applied two-board manager choice, persists only one matching `NoticeBoardPost`, and invokes the persistence helper with the complete prepared distribution. Assert it raises `DecisionError` with code `notice_post_conflict`, creates no missing second post/event, and leaves the existing partial row intact. This covers the real uncovered partial-post branch. Prove the test fails when the exact guard that rejects an incomplete existing board set is removed, restore the guard, and rerun the test green. No import-shape or code-shape test is warranted.

## Validation and boundaries

The current candidate extracts only this helper and wrapper. The full `ManagerNoticeDistributionTests` class plus the physical and notice candidate classes passed 31/31. Django check, compile validation for touched modules and `git diff --check` pass. The mutation check disabled the partial-board guard and the negative test failed with `DecisionError not raised`; the guard was restored before the 31/31 green rerun. Fresh exact-source review PASS on the corrected candidate at base `f264478468381c669d686a7a237c0d1cc3ad7966` / owner HEAD `fd284f773c35ecc0e9eaebc56041074f487a1209`. Preserve event order, source/decision causality, returned-created-post semantics, idempotent complete-set replay, conflict errors, private text storage and both call-time service paths. If either caller requires changing, or the helper cannot be moved without changing transaction, locking, revision, fencing, event, replay or command semantics, stop and refresh the plan with the concrete evidence before widening scope. Do not alter schema/API or call providers, and do not create a separate PR; hand reviewed owner commits to the manager-owned PR #357 branch.
