# Owner PR to green

## Use when

A worker has an authorized source or documentation change that should be published as a standalone owner PR. For an explicitly assigned rolling batch, use the batch route in [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md#rolling-batch-owner-handoff).

## Compose

- Owner procedure: [worker-session-goal skill](../../skills/worker-session-goal/SKILL.md).
- Canonical policy: [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md), [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md), [owner-isolated resources and cleanup](../../docs/collaboration/owner-isolated-resources-and-cleanup.md).
- Live truth: exact branch/base/head and diff, test results, review result, current PR status and hosted check runs.

## Steps

1. Refresh the JIT and inspect the exact current diff. Confirm scope and applicable validation. For plan-driven work, update implementation and validation checkboxes in the completing PR only when the corresponding work is complete and evidenced; preserve unresolved scope. Do not put final review, hosted-check, or merge events in the plan checklist. Those are PR gates recorded in GitHub, and must not be checked before they happen. Do not create a follow-up PR solely to mark delivered work complete. Under [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody), keep the artifact through this completing PR; retirement is a later successor-slice decision. Run and pass tests before PR creation: full Django suite with `--parallel 4` for Django source changes, relevant frontend checks for frontend changes, or documentation/link validation for docs-only changes. Explain why application tests do not apply to docs-only changes. Keep PR title and description accurate as work changes; do not put run IDs or head hashes in the description because GitHub associates those with the PR.
2. Dispatch a fresh read-only independent review of the exact frozen base/head/diff. Include the repository root `REVIEW.md` and active plan in the review route; the reviewer must read both before reviewing. Fix findings in the same goal, rerun relevant validation, freeze the new head and obtain a fresh review.
3. Publish a focused draft PR to `main` with scope, validation, review, limitations and resource evidence. Do not duplicate the head hash or hosted run IDs in the description; GitHub associates them with the PR. Verify the live PR state and synchronized body. Hosted CI starts on the draft and runs alongside independent review. Keep the title and description accurate as work changes; title/body-only edits skip test jobs and do not cancel active validation in the current workflow. Editing the PR base triggers validation on the new base.
4. When local gates, independent review, and all four hosted checks (`Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`) are green on the exact current head, mark the PR ready. The one-way ready transition does not trigger another test run; if checks are still pending, wait for the existing run. Do not toggle draft state as a routine step. If a substantive code correction is needed, push a new code head and rerun checks and review; title/body corrections do not require a code run.
5. Fix all failures, including failures reproduced on base and setup/workflow failures. Push the fix, revalidate, obtain fresh review after source changes, and wait for all four required contexts on the new head.
6. Hand the PR to the manager only with its URL, base/head SHA, final review result, local validation, all four green hosted-check URLs and accurate resource state.

## Stop condition

The ordinary handoff is ready only when independent review is PASS and all four required hosted checks are green on the same current PR head. Draft, pending, skipped, stale-head, or failing checks are not an ordinary handoff. Owners cannot authorize exceptions; see the canonical [exceptional hosted-check waiver policy](../../docs/collaboration/pr-testing-and-integration.md#exceptional-hosted-check-waiver) for the manager-owned infrastructure-only route.
