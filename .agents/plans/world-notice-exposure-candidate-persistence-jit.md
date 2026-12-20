# Notice-exposure candidate persistence extraction JIT

Status: fresh exact-plan review passed for the current owner branch HEAD `f1c02ef4f987a907a39412f567d4ac55c40d6352`, based on exact current main `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c`. The reviewed physical-candidate persistence source/JIT are present as rebased owner commits `3b41ad11` and `edd5016e`. The notice-exposure extraction is a pending uncommitted diff; implementation and validation may proceed within the reviewed boundary.

## Scope

Move only `world.services._record_notice_exposure_candidates` into the notice domain package `world/notices/exposure_candidates.py`. Create an inert `world/notices/__init__.py` if needed. Preserve the old `world.services` name as a compatibility wrapper and keep its `advance_run` call site and surrounding Run transaction unchanged. Keep notice posting, typed notice observation, physical candidate persistence, Run revision/fencing, snapshot/event materialization and API projection ownership outside this slice.

The manager's domain-package target is feature modules inside the single `world` Django app: notices code belongs under `world/notices/`, with no new Django app or centralized registry. The existing root-level `world/notice_observations.py` remains an interim module; do not move or alter it here. Existing tests remain in place and continue to import the service compatibility function.

## Exact source and transaction map

At owner branch base `7e7441a59a48f7e185e2f8b5e5d453a4c6d57c7c` (and current owner HEAD `f1c02ef4f987a907a39412f567d4ac55c40d6352` before the pending source diff), `_record_notice_exposure_candidates` is at `world/services.py:4725-4752`. `advance_run` calls it at `world/services.py:5100-5103`, within the existing outer Run-locked `transaction.atomic` block. The call occurs after advance event rows are persisted, physical-exposure candidates are recorded, manager notice distributions are persisted, and typed notice observations are written. It occurs before remaining staff-room coallocation outcome persistence. Keep this exact call order and transaction boundary.

Inputs are explicit: the locked `current_run`, the notice sequence watermark captured before engine advance, the pre-advance latest guest notice by board, the persisted arrival event rows from this boundary, the current Run's person map, and the supported board-location map. The helper writes only idempotent `NoticeExposureCandidate` rows through `get_or_create`; it does not create events or Evidence, open a transaction, take locks, call providers, or update Run revision. It sorts arrivals by `(sequence, id)`, sorts actor codes, accepts only guest recipients in the same Run, requires the supported board to match the arrival location, and requires the guest-audience post to precede the arrival and not exceed the pre-advance watermark. These rules prevent same-advance posts from retroactively becoming an exposure opportunity.

The new module must not import `world.services`. Keep compatibility patch interception at the service facade by forwarding the existing inputs and current `NoticeExposureCandidate` model binding explicitly. Do not combine this helper with `record_candidate_notice_observations` or `record_typed_notice_observations`: those validate physical exposure candidates and create owner observations/Evidence, which are separate behavior and causal contracts.

## Behavior evidence

`world/test_notice_exposure_candidates.py::NoticeExposureCandidateBoundaryTests` currently proves:

- a later reception arrival records exactly one candidate for the latest eligible pre-existing guest notice, and a repeated call is idempotent;
- a notice posted during the same advance is excluded by the captured watermark;
- only the arriving eligible guest receives a candidate; staff do not;
- unsupported board/audience, foreign Run sources, and notices sequenced after arrival are rejected.

Retain these tests unchanged as behavior coverage. Do not add an import-shape test. If an uncovered behavior is found, add only an assertion that can fail under a meaningful mutation of the notice ordering, recipient, or watermark rule, and prove that failure before restoring the implementation.

## Review and validation

Fresh independent exact-plan review passed on current owner HEAD `f1c02ef4f987a907a39412f567d4ac55c40d6352` with the pending source diff. Proceed with the reviewed helper move, then run the complete `NoticeExposureCandidateBoundaryTests` class, relevant `advance_run` integration coverage in `world.test_services`, Django checks, compile validation for touched modules, and `git diff --check`. Re-review the exact final source diff; report the unchanged outer transaction/order and current branch ancestry to the manager for accumulation-PR integration. Do not create a separate PR or edit the manager-owned integration branch.

If implementation requires changing `_record_typed_notice_observations`, `_persist_manager_notice_distributions`, `advance_run` ordering, transaction/lock/fence ownership, database schema or APIs, stop and refresh the JIT with the concrete contract and review it again before widening scope.
