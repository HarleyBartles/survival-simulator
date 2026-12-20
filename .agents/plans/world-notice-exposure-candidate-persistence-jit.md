# Notice-exposure candidate persistence extraction JIT

Status: source is committed as owner commit `d57a4dbf`, and JIT refresh is committed as `b54abbe7`; both are rebased onto PR #357 prior base `f264478468381c669d686a7a237c0d1cc3ad7966`. The physical candidate source/JIT are committed as `f5a073f2` and `26836ae2`. At prior base `f264478468381c669d686a7a237c0d1cc3ad7966`, fresh exact-diff review and 31/31 combined validation passed. The 31/31 suite reran on current PR #357 head `ed20c46bedaaf0d6031361763c008b41d5de7923`; fresh current-base exact-diff review PASS on owner HEAD `cc7347edee1bac5a1f7c459ad389c21c5aad991f`.

## Scope

Move only `world.services._record_notice_exposure_candidates` into the notice domain package `world/notices/exposure_candidates.py`. Create an inert `world/notices/__init__.py` if needed. Preserve the old `world.services` name as a compatibility wrapper and keep its `advance_run` call site and surrounding Run transaction unchanged. Keep notice posting, typed notice observation, physical candidate persistence, Run revision/fencing, snapshot/event materialization and API projection ownership outside this slice.

The manager's domain-package target is feature modules inside the single `world` Django app: notices code belongs under `world/notices/`, with no new Django app or centralized registry. The existing root-level `world/notice_observations.py` remains an interim module; do not move or alter it here. Existing tests remain in place and continue to import the service compatibility function.

## Exact source and transaction map

At current PR #357 head `ed20c46bedaaf0d6031361763c008b41d5de7923`, `_record_notice_exposure_candidates` is at `world/services.py:4398-4409`; the service call remains in the existing outer Run-locked `transaction.atomic` block. The call occurs after advance event rows are persisted, physical-exposure candidates are recorded, manager notice distributions are persisted, and typed notice observations are written. It occurs before remaining staff-room coallocation outcome persistence. Keep this exact call order and transaction boundary.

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

The earlier independent exact-plan review passed on the pre-refresh owner head. The source-identical tests passed before the PR #357 refresh: `NoticeExposureCandidateBoundaryTests` 5/5 and `PhysicalExposureCandidatePersistenceTests` 10/10; Django checks, compile validation and `git diff --check` passed. Re-ran those focused classes on current owner HEAD `fd284f773c35ecc0e9eaebc56041074f487a1209`: 15/15 passed across both classes, and fresh exact-source review PASS. Do not create a separate PR or edit the manager-owned integration branch.

If implementation requires changing `_record_typed_notice_observations`, `_persist_manager_notice_distributions`, `advance_run` ordering, transaction/lock/fence ownership, database schema or APIs, stop and refresh the JIT with the concrete contract and review it again before widening scope.
