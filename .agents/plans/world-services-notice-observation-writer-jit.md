# `world.services` notice-observation writer extraction JIT

Status: active implementation slice, exact base `1bc49ce7b8e0eb92d427316be7e9596b1cdb5f04` on `codex/repo-decomposition-integration`. The `4833636b..1bc49ce7` integration delta adds the pending-decision API projection and planning docs; `world/services.py`, runtime callers, and the notice behavior tests are unchanged.

## Goal

Move the existing typed notice-observation evidence/history pipeline from `world/services.py` into a focused `world/notice_observations.py` module. Preserve all observation eligibility, owner privacy, source identity, event/evidence values, idempotency, sequence allocation, query boundaries, caller ordering, transaction ownership, and `world.services` compatibility names. This is a code-organization change with no behavior or product-policy change.

## Exact source and call map

At the exact base, `world/services.py` has these adjacent functions:

- `_notice_audience_allows_owner` at lines 4779-4784.
- `_record_notice_observation` at 4787-4833, which validates same-Run post, posted event, audience and temporal ordering; derives the semantic operation key; avoids duplicate `NoticeEventName.OBSERVED` rows; allocates the next event sequence from persisted Run history; and appends one owner-scoped `Evidence` row linked to the observation event and source post.
- `_physical_exposure_candidate_inputs_for_run` at 4836-4850, which resolves persisted engine source events by event PK or unique Run sequence and loads the Stage 4 candidate rows with their source and recipient relations.
- `_record_candidate_notice_observations` at 4853-4913, which accepts only valid, distinct same-Run arrival recipients at supported reception/staff-room loci, checks the audience, chooses the latest earlier eligible typed board post, and calls the observation writer with the source-event identity.
- `_record_typed_notice_observations` at 4916-4970, which applies the candidate path, maps restaurant passage attempts to the prior entrance post, maps reception/staff-room arrivals to an earlier audience-valid post, and records occupants' observation of newly persisted posts.

`advance_run` supplies `_record_typed_notice_observations` to `complete_advance_when_no_future_work` and calls it directly in the ordinary advancement transaction. `world/runtime/advance_completion.py:49` invokes that callback after post persistence inside the existing Run unit of work. In the ordinary path, `world/services.py` calls it after engine event persistence and manager notice-post persistence, before candidate-opportunity projection and subsequent event consumers. The explicit guest-read path calls `_record_notice_observation` at `world/services.py:6438` after persisting the notice-read event; its interpretation Evidence write remains in the surrounding `advance_run` loop.

The distinct `_record_notice_exposure_candidates` producer remains in `world/services.py`. Candidate opportunities are not personal observation or Evidence and must remain separate. Engine arrival/crossing candidate producers, notice generation/distribution persistence, explicit guest-read event/interpretation creation, and all advance/Run transaction owners remain unchanged.

## Compatibility and dependency boundary

Add `world/notice_observations.py` as a dependency-neutral domain writer module. It must not import `world.services`. Keep the existing five service-visible helper names as thin wrappers so callers/tests and patch lookup remain valid. Wrappers pass collaborators resolved from `world.services` at call time, including `WorldEvent`, `Evidence`, `PhysicalExposureCandidate`, `NoticeBoardPost`, `Person`, `Location`, and the service wrapper callbacks for the other notice-writer helpers. The implementation module imports stable notice/evidence enums and definitions directly. It must not capture stale service aliases or replace the `world.services.Evidence.objects.create` patch seam.

No Run locks, atomic blocks, revision changes, fences, event writers, or command-recovery behavior move. The callers retain their current ordering and transaction scopes. Do not introduce a generic evidence repository, service locator, schema/migration change, new event, copied notice text, or audience inference from untyped events.

## Behavioral acceptance

Run existing behavior tests without adding shape-only tests:

- `world.test_notice_distribution.ManagerNoticeDistributionTests`, especially typed guest-read owner evidence, prior restaurant entrance notice on a failed passage attempt, reception/staff-room candidate consumption, rollback and retry after injected Evidence failure, exact owner/source validation, distinct same-activity source keys, and rejection of non-arrival or later-post candidate sources.
- `world.test_notice_exposure_candidates.NoticeExposureCandidateBoundaryTests`, including same-advance exclusion, cross-Run rejection, invalid audience/locus rejection, and no decision wake for an unrelated guest.
- `world.test_notice_distribution.ManagerNoticeDistributionTests.test_real_advance_persists_public_passage_and_projects_exact_post_to_its_owner` as the integrated engine-to-persisted-observation path.

These existing tests establish a real contract gap boundary and exercise the service patch seam. In particular, `test_candidate_observation_rolls_back_with_advance_and_retry_persists_once` must still fail at the injected `world.services.Evidence.objects.create` failure, roll back the source event and candidate, then persist exactly once on retry. No new test is required unless implementation exposes a concrete uncovered behavior; any new test must be demonstrated red against the relevant broken behavior.

## Review and validation

Before code changes, independently review this exact-base plan and source map. After implementation, run both focused Django modules with clean system checks, `git diff --check`, and Python compilation for the new module. Obtain a fresh independent read-only review of the exact source diff. If a test or failure-injection path cannot reach the moved writer through its existing service lookup, restore the compatibility seam before handoff. No migration or API contract change is expected.

The behavior remains governed by ADR-0012 (source-linked owner observations), ADR-0019/0020/0027 (knowledge time, owner scope and event identity), ADR-0046 (candidate opportunities separate from personal Evidence), ADR-0048 (bounded source-linked history), and ADR-0050 (physical exposure candidates). This extraction does not change their decisions or feature-map disposition; no ADR or roadmap update is required.
