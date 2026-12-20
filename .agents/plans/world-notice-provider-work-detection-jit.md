# Notice provider-work detection extraction JIT

Status: fresh exact-plan review passed on the owner candidate based on `eb2ccabda504988edec874eea28605d0afc1897b`. The bounded extraction is integrated in rolling PR #358 in `world/notices/work_detection.py` behind the compatibility wrapper. Fresh exact-source review passed with no findings; the combined notice/provider/lifecycle suite passed 42/42 on the owner candidate. Notice generation and interpretation preparation are separate batches; this JIT covers only the read-only detector that decides whether a boundary has notice-related provider work.

## Bounded scope

Move only `world.services._advance_has_notice_provider_work` into `world/notices/work_detection.py`. Preserve the exact service function name and `(run, result)` signature as a compatibility wrapper. Resolve `_pending_notice_distribution_requests`, event/task enums, activity enum, guest role, `DecisionPacket`, and `NoticeReadOption` from service globals at wrapper invocation. Keep `_pending_notice_distribution_requests` and its relational ownership in `world.services`.

Do not move or change `advance_run`, provider-work claims, RunRuntime ownership/fences, provider attempt recording, generation/interpretation preparation, result persistence, retry recovery or durable event/Evidence writes. The new helper is read-only apart from none; it returns the existing boolean contract. It must not import `world.services` or add transactions, locks or writes.

## Current source and observable contract

At owner HEAD `eb2ccabd`, `_pending_notice_distribution_requests` is at `world/services.py:3877`, `_advance_has_notice_provider_work` at `:4070`, and `advance_run` passes it to `prepare_advance_boundary` at `:4272`. The detector returns true when a pending notice-distribution request exists, when the engine result has a completed guest notice-posting task, or when a completed reception-read activity is tied to a persisted `NoticeReadOption`. For read activities it loads the matching Activity and causal decision packet; non-guest, missing-decision, non-reception/non-read and non-notice-read cases remain false.

The caller uses this result to claim per-revision advance provider work before notice generation and interpretation. The detector must preserve query order and short-circuit behavior and must not start a provider. Existing behavior evidence calls the facade in `world.runs.tests.test_run_api.RunApiBehaviorTests.test_staff_task_notice_completion_enters_provider_work_claim_path` and `world.runs.tests.test_run_api.RunApiBehaviorTests.test_ambiguous_notice_interpretation_fails_boundary_work_for_operator_recovery`; stale-owner coverage patches `world.services._advance_has_notice_provider_work` and must keep that interception point. These class paths reflect the PR #359 test-package candidate, following the merged PR #358 endpoint-package work.

## Validation and review

Fresh exact-plan review against `eb2ccabd` passed with no findings. The implementation moves only the detector body into `world/notices/work_detection.py`, retains the service wrapper and existing call site, and adds no change-detector test. The three mapped provider-work/stale-owner cases passed 3/3. Fresh exact-source review confirms detection order, call-time patch bindings, and unchanged provider-claim, fence, runtime and persistence ownership. The combined notice/provider/lifecycle suite passed 42/42, and Django system checks, compile validation, and `git diff --check` passed. Changed-plan relative-link validation passed for both updated plans; rerun affected validation after any review finding.

The reviewed owner handoff is admitted to manager-owned rolling PR #358. Re-run the combined validation and review on the integrated exact head. If the detector cannot move without changing claim or call semantics, keep it in services and document the reason.
