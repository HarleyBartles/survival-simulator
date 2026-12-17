# PR testing and integration

## Owner gate before publication

The PR owner runs applicable local checks before publishing. Django source changes require the full Django suite with `--parallel 4`. Frontend changes require relevant frontend checks. Docs-only changes require applicable documentation/link validation and a note explaining why application tests do not apply. Fix every required failure, including failures reproduced on base and workflow/setup failures.

Keep the PR draft through implementation, focused checks and fresh exact-head independent review. The owner publishes and maintains the PR. When ready, mark it ready for review to start hosted checks, then monitor the required `Django tests` and `Frontend checks` to completion. Both must pass on the exact current PR head. A skipped, missing, pending, or failing check is not green. If source changes after review or checks, obtain fresh review and rerun CI on the new exact head.

The required workflow skips jobs for draft PRs and checks a PR when it is opened, reopened, synchronized with a new head, or marked ready for review. An `edited` event starts the two test jobs only when the PR base branch changes to `main`; title/body-only edits skip the jobs with distinct non-required check names and an isolated concurrency group, so they neither satisfy required checks nor cancel active validation. Returning a PR to draft cancels an in-flight run. The workflow also checks the merge-group commit, so verify those results before merge when a merge queue is configured. A manual re-run of an existing code-change or base-retarget run keeps its original event and SHA and still runs the selected jobs.

The worker handoff includes PR URL, exact base/head, fresh review result, applicable local validation, both green hosted check URLs for that head, limitations and resource state. The manager independently verifies live GitHub evidence; the owner report is a pointer, not proof.

The user authorizes assigned sessions to use the existing logged-in GitHub CLI (`gh`) for repository work, including PR updates and the manager's serialized ready/merge operations. Prefer connected GitHub tools when they support the operation and use `gh` when needed. Never reveal or copy credentials. Before consequential writes, verify the account, exact PR/base/head, review, checks and current state; verify the resulting state afterward. This authorization does not expand the assigned repository or PR scope.

## Serialized integration

The manager admits and merges one verified PR at a time. If merge-group validation is configured, require its checks on the merge-group commit before merge. If it fails, route the exact failure back to the PR owner for repair and revalidation. After merge, fetch and fast-forward main, reconcile affected shared/durable status, and confirm the dashboard's fetched revision and assignments.

Do not mark work complete because a PR is draft, merely published, or has a passing check on an old head. A test failure remains a gate even when it is present on base; provenance does not make a failure pass.

## Procedures

- Owners: [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).
- Managers: [serialized PR integration playbook](../../playbooks/collaboration/serialized-pr-integration.md).
