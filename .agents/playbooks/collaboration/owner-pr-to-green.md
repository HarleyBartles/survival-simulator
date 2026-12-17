# Owner PR to green

## Use when

A worker has an authorized source or documentation change that should be published and handed to the manager for serialized integration.

## Compose

- Owner procedure: [worker-session-goal skill](../../skills/worker-session-goal/SKILL.md).
- Canonical policy: [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md), [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md), [resource leases and recovery](../../docs/collaboration/resource-leases-and-recovery.md).
- Live truth: exact branch/base/head and diff, test results, review result, current PR status and hosted check runs.

## Steps

1. Refresh the JIT and inspect the exact current diff. Confirm scope and applicable validation. For a slice that completes or supersedes planning artifacts, follow [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody): promote durable knowledge and keep the artifact through this completing PR; retirement belongs to the first substantive commit of a later slice, after refresh confirms both the artifact and promoted content are in its base. Run and pass tests before PR creation: full Django suite with `--parallel 4` for Django source changes, relevant frontend checks for frontend changes, or documentation/link validation for docs-only changes. Explain why application tests do not apply to docs-only changes.
2. Dispatch a fresh read-only independent review of the exact frozen base/head/diff. Fix findings in the same goal, rerun relevant validation, freeze the new head and obtain a fresh review.
3. Publish a focused draft PR to `main` with exact refs, scope, validation, review, limitations and resource evidence. Verify the live PR state and synchronized body. Hosted CI starts on the draft and runs alongside independent review.
4. When local gates, independent review, and both hosted checks are green on the exact current head, mark the PR ready. The ready transition does not trigger another test run; if checks are still pending, wait for the existing run.
5. Fix all failures, including failures reproduced on base and setup/workflow failures. Push the fix, revalidate, obtain fresh review after source changes, and wait for both required checks on the new head.
6. Hand the PR to the manager only with its URL, base/head SHA, final review result, local validation, both green hosted-check URLs and accurate resource state.

## Stop condition

The ordinary handoff is ready only when independent review is PASS and both hosted checks are green on the same current PR head. Draft, pending, skipped, stale-head, or failing checks are not an ordinary handoff. Owners cannot authorize exceptions; see the canonical [exceptional hosted-check waiver policy](../../docs/collaboration/pr-testing-and-integration.md#exceptional-hosted-check-waiver) for the manager-owned infrastructure-only route.
