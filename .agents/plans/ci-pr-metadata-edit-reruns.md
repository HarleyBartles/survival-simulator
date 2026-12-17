# CI runs for pull request metadata edits

## Exact source pin

- Repository: `HarleyBartles/survival-simulator`
- Base: `main@21892da2cc1ef2cdd6dcc5edadbb4a3e9cdcadd5` (also the exact starting worktree HEAD)
- Worktree: `C:\Users\hbart\.codex\worktrees\pr-metadata-ci-filter\survival-simulator`
- Branch: `codex/pr-metadata-ci-filter`
- Scope: the PR test workflow and its canonical PR testing guidance. Do not change branch protection, required-check configuration, or exception policy.

## Current behavior and evidence

`.github/workflows/pull-request-tests.yml` lines 3-15 subscribes to `pull_request` actions including `edited`, plus `merge_group/checks_requested`. Both jobs at lines 29-30 and 57-58 run for every non-draft `pull_request` event. Consequently a title/body-only `edited` event starts both expensive jobs. The workflow already keeps checks off drafts and does not define `workflow_dispatch`. Its workflow-level concurrency group is shared per PR and cancels in-progress runs, so a skipped metadata-only workflow could still cancel the actual code test unless its run is isolated from the normal test concurrency group.

GitHub documents that a job skipped by a job-level condition reports success and does not block merging even when it is configured as a required check ([conditions reference](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions)). Therefore skipped metadata-event jobs must not use the required `Django tests` or `Frontend checks` names: a metadata run must not manufacture a passing required context while a code run for that same SHA is still pending.

`.agents/docs/collaboration/pr-testing-and-integration.md` line 9 currently summarizes the workflow as starting when a PR is “edited while targeting `main`”; make this precise when the filter lands. `.agents/playbooks/collaboration/owner-pr-to-green.md` requires both named checks to pass on the current exact head and says no merge until both pass. Preserve that policy and the existing job names.

The queued item `ci-pr-metadata-edit-reruns` in the shared manager queue includes a separate proposal to make required checks non-blocking for exceptional bypasses. That policy/branch-protection change is explicitly outside this goal. The workflow PR must leave both checks required and blocking; the queue item needs manager reconciliation before its broader success condition can be considered complete.

GitHub's event documentation lists `edited`, `synchronize`, and `ready_for_review` as `pull_request` activity types and says activity types can be selected in workflow configuration ([event reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request)). A documented GitHub event payload implementation example distinguishes title/body edits from base retargets using `changes.base.ref.from`: title/body edits leave it empty, whereas a retarget carries the previous base ref ([example and rationale](https://github.com/vince-riv/argo-diff#github-actions)). The payload signal is therefore the PR `edited` action plus a non-empty `github.event.changes.base.ref.from`, not whether the current title/body differ from an API-fetched PR snapshot.

## Recommended change

Keep the `edited` subscription so a PR retargeted to `main` still validates its new merge base. Add the same narrow job condition to Django and Frontend:

```yaml
if: >-
  ${{ github.event_name == 'merge_group' ||
      (github.event_name == 'pull_request' &&
       github.event.pull_request.draft == false &&
       (github.event.action != 'edited' ||
        github.event.changes.base.ref.from != '')) }}
```

This preserves all non-`edited` PR triggers, every `merge_group` run, ready-for-review, code synchronization, open/reopen, and base-retarget edits to `main`. It skips both expensive jobs for title/body-only `edited` events, whose `changes.base.ref.from` is absent/empty. Give skipped metadata jobs distinct dynamic check names (for example, `Django tests (metadata edit ignored)` and `Frontend checks (metadata edit ignored)`); use the existing required job names on every event that runs tests. This prevents a skipped metadata job from reporting success under a required context. Change the concurrency group suffix so ordinary test events share a stable `tests` suffix, while metadata-only `edited` events use their unique `github.run_id`; this prevents them cancelling an in-progress test for the same PR. Base-retarget edits remain in the `tests` group and cancel stale checks because their merge base changed. Keep the draft check. Do not add `workflow_dispatch`: GitHub's native re-run reruns the selected jobs against the original event/SHA, so a manual re-run of an actual code, ready, base-retarget, or merge-group run continues to work. A metadata-only event has no changed code needing a new test run; the prior checks for its unchanged head remain authoritative.

GitHub Actions documents that a missing context property evaluates to an empty string and that loose comparisons coerce null/empty strings to numeric zero, so an absent `changes.base.ref.from` compares equal to `''` ([contexts reference](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts), [expression reference](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions)). The local fixture harness models both lookup and comparison behavior. A malformed/unrecognized `edited` event with an absent base-change marker is treated like a metadata-only edit; this relies on GitHub's `pull_request.edited` event contract that editable PR fields are title, body, and base. If an actual payload demonstrates another meaningful edited field, extend the condition to preserve it before merging.

`jobs.<job_id>.name` supports an expression-backed display name, including a context value, so the metadata-only jobs can be visibly distinct from required contexts without changing the names on test-running events ([workflow variables example](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-variables)). This workflow uses only fixed string branches in the expression, not user-controlled PR text.

## Falsifiable acceptance

Use representative `pull_request` event JSON fixtures matching GitHub's documented event fields. `tools/test_pull_request_workflow_filter.py` extracts and evaluates each actual job condition, dynamic job name, and concurrency group from the workflow file, including GitHub's missing-property and null/empty-string coercion; it also checks that tested activity types remain subscribed. Cross-check the extracted expressions using GitHub's expression implementation or hosted workflow execution; the harness does not maintain a second copy of the run/skip policy:

1. `action=edited`, `changes.body.from` only, ready PR: both heavy jobs are skipped.
2. `action=edited`, `changes.title.from` only, ready PR: both heavy jobs are skipped.
3. `action=edited`, `changes.base.ref.from="release"`, ready PR now targeting `main`: both jobs run.
4. `action=synchronize`, ready PR with a changed head SHA: both jobs run.
5. `action=ready_for_review`, ready PR: both jobs run.
6. `action=opened` / `reopened`, ready PR: both jobs run.
7. `action=edited`, draft PR: heavy jobs remain skipped, including base-retarget edits while draft.
8. `event_name=merge_group`, `action=checks_requested`: both jobs run.
9. Native re-run of a prior synchronize or base-retarget run uses the same triggering event and still runs both jobs.
10. A title/body edit's check names differ from the two required names and its unique concurrency key does not cancel an in-progress `tests`-group run for the same PR; a base-retarget edit keeps the exact required job names and remains in the shared `tests` group, replacing stale in-progress validation.

Demonstrate the fixture assertion is meaningful by changing the parsed condition in memory temporarily so a title/body edit is treated as a run; the relevant skip assertion must fail, then restore the intended condition. GitHub's `pull_request` event reference documents that jobs run against the pull request merge branch, and its security guidance explicitly says the workflow file is loaded from that merge commit. This PR can therefore exercise its own filter before merge ([event reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request), [workflow-file source](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target)). First publish as draft, complete exact review and local validation, mark ready once, and wait for both required checks to pass on the exact code head. Then perform exactly one controlled title or body edit while ready and observe the resulting workflow run: both metadata-specific jobs must be skipped without runner jobs, and the prior `Django tests` / `Frontend checks` contexts for the unchanged head must remain green. Do not edit PR metadata again after this verification. The edit is an intentional validation event; no full test rerun should result.

## Validation and handoff gates

- Before workflow edits: freeze this JIT at exact base `21892da2cc1ef2cdd6dcc5edadbb4a3e9cdcadd5`, compute its SHA-256, and report path/hash/base to the manager.
- Local: YAML/workflow lint and fixture-backed behavior checks; `git diff --check`.
- Review: fresh independent read-only exact-head review after all changes; fix and re-review any finding.
- PR: publish OPEN/DRAFT; after local validation and exact review pass, mark ready once and own repairs until both required hosted checks pass on the exact code head. Then perform exactly one title/body-only edit while ready to validate GitHub's actual metadata-event behavior. Verify the two metadata-specific jobs skip without runner execution and that both previously green required contexts remain green for the unchanged head. Do not perform further metadata edits, mark ready again, or merge. This tests the workflow file loaded from the PR merge commit before merge.
- No repository tests or runtime resources beyond what this workflow-only contract needs. No Run resources or Session 4 worktree.

## Open integration discrepancy

The JIT resolves only duplicate metadata-triggered runs. It does not implement the manager-queue row's branch-protection/exception bypass proposal. Required checks remain blocking; the manager must separately revise or split that queue item if it still wants the exception policy pursued.
