# Static CI contexts and manager exception policy

## Exact source pin

- Repository: `HarleyBartles/survival-simulator`
- Base: `main`
- Starting `origin/main`: `099549c1d7d3af3bbdff7c00ed31054f4e5de3f1` (PR #283 merged)
- Worktree: `C:\Users\hbart\.codex\worktrees\ci-exceptional-hosted-check-bypass\survival-simulator`
- Branch: `codex/ci-static-required-context-policy`
- Goal: ensure metadata-only pull request edits keep static check names without runner work, and document ordinary PR gates plus the manager-only exceptional hosted status policy.

## Verified baseline and boundaries

- PR #283 is merged at `099549c1`; do not edit or rerun it.
- The manager removed only `required_status_checks` from classic protection for `main`. The manager reported a readback showing `enforce_admins=true` and all other fields unchanged. No branch protection writes are in scope for this goal.
- `.github/workflows/pull-request-tests.yml` triggers pull requests on `opened`, `reopened`, `synchronize`, and `edited`, and merge groups on `checks_requested`. It intentionally omits ready/draft conversion events. Metadata `edited` skips both heavy jobs and isolates concurrency, but current dynamic job names cause GitHub to emit literal expression text for skipped jobs. This made the required static contexts appear Expected after PR #283's metadata-only edit.
- `tools/test_pull_request_workflow_filter.py` models conditions, job names, payloads, and concurrency. Its metadata test currently expects names different from required names; update it to assert exact static names while the metadata jobs remain skipped.
- Applicable local CI validation for this workflow-only change is the targeted workflow fixture test plus YAML/whitespace checks. Docs-only sections do not need application tests.
- Preserve draft open/reopen/synchronize checks, base-retarget validation, merge-group validation, isolated metadata concurrency, and native reruns. No ready event should start a duplicate run.

## Intended behavior and policy

1. Use literal static job names exactly `Frontend checks` and `Django tests` for every workflow run. Keep the existing job-level conditions, so title/body/label/draft metadata edits do not allocate runners and skipped jobs report the static names GitHub protection recognizes. Do not suppress base retargets or code/merge-group validation.
2. Keep ordinary handoff green: owners run applicable local checks before PR creation, repair every actual test, workflow, setup, or product failure, obtain fresh independent review, and hand off with hosted checks green on the exact current head.
3. The manager alone may authorize an exceptional merge without a current green hosted status in either of two bounded cases. Both routes still require applicable local validation and fresh independent review on the unchanged exact merge head:
   - verified external GitHub Actions/runner/service infrastructure outage; or
   - GitHub status aggregation/reporting is broken or Expected after a full successful hosted run on the unchanged exact PR head (for example a later metadata-only skipped run).
4. For the aggregation case, manager verifies unchanged current head, a completed full green hosted run on that exact SHA, applicable local validation on that SHA, fresh independent review on that SHA, and no actual test failure. The exception cannot waive an actual test failure or repository-owned workflow/setup defect. Any head change invalidates prior evidence. Record reason and evidence in the manager-owned handoff/queue record, not the PR body.
5. Owners finalize the title/body before the first hosted run; PR descriptions omit hosted run IDs and head hashes because GitHub links them to the PR. After CI starts, do not change title/body/labels. Once the exact-head run is green, metadata stays frozen except the single gated transition from draft to ready. The owner may make that transition after local checks, independent review, and hosted checks are green; because `ready_for_review` is not subscribed, it does not start duplicate CI. Do not toggle draft state afterward. If substantive correction is needed, commit/push a new head and rerun checks and review.

## Files and implementation order

- `tools/test_pull_request_workflow_filter.py`: first update the metadata expectation to require exact static contexts while confirming both jobs are skipped. Run it before workflow edits to demonstrate the current regression fails.
- `.github/workflows/pull-request-tests.yml`: replace dynamic expression names with literal static names and accurate comments; retain conditions and concurrency.
- `.agents/docs/collaboration/pr-testing-and-integration.md`: canonical manager exception criteria, evidence, and PR metadata freeze policy.
- `.agents/skills/manager-loop/SKILL.md`: concise manager integration route to the exact-head status aggregation exception and its evidence requirements.
- `.agents/playbooks/collaboration/owner-pr-to-green.md`: owner PR description finalization and post-CI freeze steps.
- `.agents/playbooks/collaboration/serialized-pr-integration.md`: manager verification and exception branch.

## Validation and review

1. Obtain a fresh independent read-only review of this exact plan before implementation. Reconcile findings and re-review if plan scope changes.
2. Change the test first, run its metadata case and show it fails because existing workflow names are dynamic; then fix the job names and run the full targeted workflow fixture suite. This is required falsifiable coverage, not a test receipt.
3. Parse/validate workflow YAML with available repository tooling and run `git diff --check`. Confirm fixture coverage for metadata skip/static names, base retarget, draft open/reopen/synchronize, ready transition omission, merge group, reruns, and concurrency isolation.
4. Update policy sources and playbooks; inspect linked references and ensure owner gates remain explicit and the manager exception is limited to the two documented circumstances.
5. Freeze the final diff and request fresh independent read-only review of exact base/head. Address findings in this goal and repeat focused validation and review after any change.
6. Publish a draft PR with final title/body before its first hosted run. Do not put run IDs or head SHAs in its body. Run applicable local validation first, obtain review, and let hosted CI run. Do not edit title/body/labels after CI begins; after gates pass, make the one-way draft-to-ready transition. Any substantive correction uses a new code head with fresh CI and review.
7. Hand the green exact-head PR to the manager for serialized integration. No GitHub protection changes or #283 changes are in scope.

## Stop condition

Complete when metadata-only edits skip runner jobs yet expose the exact static check names; the draft/code/base/merge-group trigger behavior is preserved; canonical policy, manager skill, and owner/integration playbooks consistently state the ordinary green gate, the two narrow manager-only exceptions, evidence custody, and metadata freeze; targeted validation and fresh independent final review pass; and the draft PR is handed off for manager integration.
