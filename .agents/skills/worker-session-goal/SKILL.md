---
name: worker-session-goal
description: Use when carrying out an assigned Survival Simulator goal across a worktree, validation, review, and handoff.
---

# Worker session goal

The worker owns their goal, isolated branch/worktree, validation, independent review/fixes, PR publication and hosted CI through a green handoff. The manager owns shared assignment reconciliation and serialized merge.

## Routine owner-run work

An active owner goal authorizes its stated scope. Ordinary bounded Django tests, an owner-isolated disposable test helper, and routine local API, Run or provider work within that scope are BAU; they do not need separate manager clearance. Verify the helper identity, run one top-level test command per helper schema at a time, keep workloads finite, and clean only the exact owned helper. This local test-runner rule is not a global schedule across sessions. This does not override a goal or user/product instruction that excludes a test, API, Run, provider/model call or resource. Escalate only for unusual shared-resource pressure, cross-session impact, credential/access changes or an explicit user/product boundary.

## Establish the actual goal

In your own thread, call `goals__get_goal` before task-specific inspection or worktree creation. If none exists and the assignment is authorized, create one and verify the returned status and objective. Do not create a second goal when an unfinished goal exists. Report the actual result and mirror it on the owner card. A chat assignment or card heading does not create a goal.

Keep the card at `roadmap-coordination/sessions/session-N.md`, regardless of roadmap stage. Read and preserve its existing history. Build a complete validated replacement in a temporary sibling, inspect the diff, then atomically replace the live card. If a write is uncertain, stop and recover from verified history rather than recreating it silently.

See [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md) for lifecycle and handoff policy.

## Work in an isolated branch

Refresh the assigned JIT against the actual base. Keep work scoped and use a separate worktree. File overlap is merge order, not a blocker; continue independent work and report exact interfaces, conflicts and dependencies. Before claiming blocked, identify the specific operation or acceptance case that cannot proceed, check for a safe in-goal contract, and provide the owner and exact clearing event.

At the first substantive commit of a successor slice, apply [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody) to in-scope plans and other planning artifacts. Retain them through their completing PR; retire only after refreshed main contains both the artifact and its promoted durable content and its full scope is complete or explicitly abandoned.

Use [parallel work and unblocking](../../docs/collaboration/parallel-work-and-unblocking.md). For owner-isolated setup/cleanup or an actual shared-resource conflict, use [owner-isolated resources and cleanup](../../docs/collaboration/owner-isolated-resources-and-cleanup.md) and the [local simulation operations skill](../local-simulation-operations/SKILL.md).

## Validate, review and publish

Run applicable local checks before publishing: full Django suite with `--parallel 4` for Django source changes, relevant frontend checks for frontend changes, and applicable documentation validation for docs-only changes. Fix failures before publication, including failures reproduced on base and test/setup errors that prevent a valid result.

Obtain a fresh independent read-only review of the exact frozen final diff. Fix findings, rerun relevant validation, and obtain a fresh review of the corrected head. Publish a focused draft PR, then mark it ready only when local checks and review are green. Monitor the required hosted checks and fix every failure until both pass on the exact current head. After source changes, refresh review and CI.

Use [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md) and the [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).

## Handoff and close

Hand off only a PR with exact base/head, fresh exact-head review PASS, applicable local results, both passing hosted-check URLs, limitations and accurate resource state. The manager verifies and performs serialized integration. Complete the goal only when its deliverable, including any explicitly included blocker handoff, is achieved. The roadmap slice remains blocked after a blocker handoff.

Use [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md). Before any peer message, use the fresh roster/list/metadata/same-ID/send check in [thread routing and communication](../../docs/collaboration/thread-routing-and-communication.md). Ordinary progress goes to the manager thread.
