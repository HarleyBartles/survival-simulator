# PR testing and integration

## Standalone owner PR gate

Use this lane for a standalone owner-owned PR. The owner runs applicable local checks before publishing. Follow the current repository gate for the change: Django source changes run the complete Django suite when required by that gate; frontend changes run relevant frontend checks; docs-only changes run applicable documentation/link validation and explain why application tests do not apply. Fix every required failure, including failures reproduced on base and workflow/setup failures. An environment/setup error is not test evidence.

Keep the PR draft through implementation, focused checks and fresh exact-head independent review. The owner runs applicable local checks before creating the PR, then publishes it as a draft. Draft status remains the no-merge signal. Hosted CI starts on the draft PR and can run while independent review proceeds. The manager-enforced merge gates are the four distinct contexts `Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`; all four must pass on the exact current head before the owner marks the PR ready. A skipped, missing, pending, or failing check is not green for ordinary handoff. If source changes after review or checks, obtain fresh review and rerun CI on the new exact head.

Once those gates pass, the owner makes the normal one-way ready-for-review transition; no additional user approval or manager permission is needed for this routine step. Do not treat a JIT's scope exclusions or blanket draft/no-ready/no-merge wording as a continuing hold by itself. Keep the PR draft only when a current user instruction or explicit manager hold requires it, or when acceptance, review, checks, or a relevant unresolved product decision remains open. A restriction on Runs, provider/model calls, or behavior implementation limits that work; it does not prevent readiness or integration of a separately authorized, complete PR. The manager remains responsible for independent verification and serialized merge.

The workflow runs for PR `opened`, `reopened`, and `synchronize` events, including drafts. It does not subscribe to `ready_for_review` or `converted_to_draft`, so the gated one-way draft-to-ready transition does not start duplicate checks or cancel same-head CI. An `edited` event starts tests only when the PR base changes. Title/body-only edits skip the jobs at the job condition, while their job names remain the static manager-enforced contexts `Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`; the skip consumes no runner time and GitHub reports a skipped conditional job as successful. Metadata events use an isolated concurrency group so they cannot cancel active validation. Base-retarget edits keep the same static contexts and run all four jobs. The workflow also checks the merge-group commit, so verify all four results before merge when a merge queue is configured. A manual re-run of an existing code-change or base-retarget run keeps its original event and SHA and still runs the selected jobs.

The standalone worker handoff includes PR URL, exact base/head, fresh review result, applicable local validation, the four green hosted check URLs for that head, limitations and resource state. The manager independently verifies live GitHub evidence; the owner report is a pointer, not proof.

## Rolling-batch owner handoff

Use this lane only when the manager has opened a manager-owned accumulation PR for one authorized workstream. Each owner starts from current `main` by default, in an isolated branch/worktree, and delivers a clean reviewed commit chain with exact base, scope, interfaces, relevant local validation, fresh independent exact-diff review, and accurate resource disposition. The owner does not create a per-batch PR. The manager owns the accumulation PR, serialized admission, ordinary cherry-pick/conflict resolution, final combined review, hosted checks, and merge.

Owners may use an accumulation head or a particular dependency commit only when their slice has a concrete dependency that cannot reasonably wait for the next main cut. State that dependency and keep the domain owner responsible for its semantics. Otherwise, an unrelated accumulation advance does not require a rebase: the manager compares the intervening source/test/documentation delta, preserves still-valid owner evidence, and asks for refreshed review or validation only when that delta changes behavior, a contract, ownership, test meaning, or the acceptance surface.

For a rolling batch, local validation is chosen from the changed behavior and actual delta. Run the focused behavior and static checks needed to prove the owner’s contract; do not rerun a complete local suite solely because unrelated work advanced the accumulation head. A test/setup failure is reported as such, not as a behavioral result. The manager requires a fresh independent review of the final combined exact head and all four required hosted checks on that head before the cut. At a coherent green checkpoint, merge the accumulation PR and fast-forward `main`; open the next accumulation PR from that exact main only when the same authorized workstream continues and regroup direction permits it.

The user authorizes assigned sessions to use the existing logged-in GitHub CLI (`gh`) for repository work, including PR updates and the manager's serialized ready/merge operations. Prefer connected GitHub tools when they support the operation and use `gh` when needed. Never reveal or copy credentials. Before consequential writes, verify the account, exact PR/base/head, review, checks and current state; verify the resulting state afterward. This authorization does not expand the assigned repository or PR scope.

## Serialized integration

The manager admits and merges one verified PR at a time. If merge-group validation is configured, require its checks on the merge-group commit before merge. If it fails, route the exact failure back to the PR owner for repair and revalidation. After merge, fetch and fast-forward main, reconcile affected shared/durable status, and confirm the dashboard's fetched revision and assignments.

Do not mark work complete because a PR is draft, merely published, or has a passing check on an old head. A test failure remains a gate even when it is present on base; provenance does not make a failure pass.

## Exceptional hosted-check waiver

Green exact-head hosted checks remain the ordinary owner handoff and manager merge gate. Owners must run all applicable local checks and fix actionable code, test, workflow, and repository setup failures before normal handoff. Only the manager may authorize an exception for a specific merge, and only for either of these cases:

- GitHub Actions, runner, or external service infrastructure prevented a trustworthy hosted result; or
- GitHub status reporting/aggregation is broken or reports checks as Expected after a completed full successful hosted run on the unchanged exact PR head, such as a later metadata-only skipped run.

Both exception types require applicable local validation and fresh independent review on the unchanged exact merge head. For the status aggregation case, the manager additionally verifies that the full successful hosted run tested that exact SHA and that no actual test failure exists. Neither route can waive an actual test failure, repository-owned workflow/setup defect, unexplained failure, missing local validation, stale review, or changed candidate. Owners still diagnose and fix hosted failures before ordinary handoff; this exception does not make hosted checks generally optional.

Record the exception in the manager-owned handoff or coordination record, not the PR description: PR/base/head; required contexts and relevant run URLs/conclusions; unchanged-head proof and full exact-head green run for aggregation failures, or evidence diagnosing external infrastructure for outages; exact local commands/results on the merge candidate; fresh independent review result and reviewed head; reason, scope, residual risk, explicit manager approval and timestamp. If a merge queue is configured, include the exact merge-group candidate and validate it locally, or do not waive that candidate's checks. Record merge actor/method and resulting merge SHA afterward. Any head or merge candidate change invalidates the exception and requires fresh validation and review.

Hosted checks remain visible and continue to run, but the repository's `main` branch protection does not make their status a technical merge blocker. This is a process-controlled gate: normal merges still require all four manager-enforced contexts (`Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`) green, and the manager owns every exception decision. Keep branch protection and ruleset configuration unchanged unless the user directs otherwise. No worker may infer merge authority from locally passing tests or review alone.

## PR metadata updates and validation

Keep the PR title and description accurate as the work changes. Do not put run IDs or head hashes in the description; GitHub associates runs and commits with the PR. In the current workflow, title/body-only `edited` events start a workflow whose four test jobs are skipped by their job conditions. Their isolated concurrency group prevents a metadata-only workflow from cancelling an active code-validation run. Updating the description therefore does not require a new test run or a new code head. An edit to the PR base is different: it runs all four test jobs and shares their concurrency group, so the new base validation supersedes an in-flight run.

After local checks, fresh independent exact-head review and all four required hosted checks pass, make the normal one-way draft-to-ready transition. The workflow does not run on `ready_for_review`, so that transition does not start duplicate checks. Do not toggle a ready PR back to draft as a routine workflow step. Any code change, including a correction needed after review, requires a new exact-head review and hosted checks; title/body corrections do not.

## Rolling accumulation PRs for one large refactor

When one authorized refactor is the only active workstream and several isolated owners are delivering substantial batches, keep one manager-owned accumulation PR open at a time. Owners hand off reviewed commits from isolated worktrees; the manager integrates batches sequentially, resolves source/plan conflicts, and owns the combined exact-head review and required hosted checks. Do not turn the stream into a separate PR per batch.

Keep the accumulation PR draft until the integrated head has fresh independent review and all four required hosted checks green. The manager then performs the one-way ready transition and merges at a substantial, stable checkpoint. Fast-forward `main`, open the next accumulation PR from that exact main, and continue the same workstream there. This keeps a long refactor moving without leaving one oversized PR open indefinitely. At the first substantive commit in the successor PR, apply Completed Artifact Custody: retire only completed plans whose delivered outcome is present in main and promoted to its canonical home; keep active, future, mixed, and uncertain plans. Update the parent decomposition map and inbound links in that same successor slice.

## Procedures

- Owners: [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).
- Managers: [serialized PR integration playbook](../../playbooks/collaboration/serialized-pr-integration.md).
