# PR testing and integration

## Owner gate before publication

The PR owner runs applicable local checks before publishing. Django source changes require the full Django suite with `--parallel 4`. Frontend changes require relevant frontend checks. Docs-only changes require applicable documentation/link validation and a note explaining why application tests do not apply. Fix every required failure, including failures reproduced on base and workflow/setup failures.

Keep the PR draft through implementation, focused checks and fresh exact-head independent review. The owner runs applicable local checks before creating the PR, then publishes it as a draft. Draft status remains the no-merge signal. Hosted CI starts on the draft PR and can run while independent review proceeds. Both `Django tests` and `Frontend checks` must pass on the exact current head before the owner marks the PR ready. A skipped, missing, pending, or failing check is not green for ordinary handoff. If source changes after review or checks, obtain fresh review and rerun CI on the new exact head.

The workflow runs for PR `opened`, `reopened`, and `synchronize` events, including drafts. It does not subscribe to `ready_for_review` or `converted_to_draft`, so changing draft state neither starts duplicate checks nor cancels same-head CI. An `edited` event starts tests only when the PR base changes; title/body-only edits skip the jobs with distinct non-required check names and an isolated concurrency group, so they neither satisfy required contexts nor cancel active validation. Base-retarget edits keep the exact required check names. The workflow also checks the merge-group commit, so verify those results before merge when a merge queue is configured. A manual re-run of an existing code-change or base-retarget run keeps its original event and SHA and still runs the selected jobs.

The worker handoff includes PR URL, exact base/head, fresh review result, applicable local validation, both green hosted check URLs for that head, limitations and resource state. The manager independently verifies live GitHub evidence; the owner report is a pointer, not proof.

The user authorizes assigned sessions to use the existing logged-in GitHub CLI (`gh`) for repository work, including PR updates and the manager's serialized ready/merge operations. Prefer connected GitHub tools when they support the operation and use `gh` when needed. Never reveal or copy credentials. Before consequential writes, verify the account, exact PR/base/head, review, checks and current state; verify the resulting state afterward. This authorization does not expand the assigned repository or PR scope.

## Serialized integration

The manager admits and merges one verified PR at a time. If merge-group validation is configured, require its checks on the merge-group commit before merge. If it fails, route the exact failure back to the PR owner for repair and revalidation. After merge, fetch and fast-forward main, reconcile affected shared/durable status, and confirm the dashboard's fetched revision and assignments.

Do not mark work complete because a PR is draft, merely published, or has a passing check on an old head. A test failure remains a gate even when it is present on base; provenance does not make a failure pass.

## Exceptional hosted-check waiver

Green exact-head hosted checks remain the ordinary owner handoff and manager merge gate. Owners must run all applicable local checks and fix actionable code, test, workflow, and repository setup failures. Only the manager may waive the hosted-check result for a specific merge, and only when evidence shows GitHub Actions or external runner/service infrastructure prevented a trustworthy result. The waiver does not waive local tests, a fresh independent exact-head review, or the requirement to fix product/test failures. A failing assertion, repository-owned workflow/setup defect, unexplained failure, missing local validation, stale review, or changed candidate is never eligible.

Record the decision in the PR before merge: exact PR/base/head; required check names and run IDs/URLs/conclusions; evidence for the external infrastructure diagnosis; exact local commands and successful results on the merge candidate; fresh independent review URL/result and reviewed head; reason, scope, and residual risk; explicit manager approval and timestamp. If a merge queue is configured, include the exact merge-group candidate SHA and validate that candidate locally, or do not waive its checks. Record the merge actor/method and resulting merge SHA afterward. Any head or merge candidate change invalidates the waiver and requires fresh validation and review.

Hosted checks remain visible and continue to run, but the repository's `main` branch protection no longer makes their status a technical merge blocker. This is a process-controlled exception: normal merges still require both hosted checks green, and the manager owns every exception decision. No worker may infer merge authority from locally passing tests or review alone.

## Procedures

- Owners: [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).
- Managers: [serialized PR integration playbook](../../playbooks/collaboration/serialized-pr-integration.md).
