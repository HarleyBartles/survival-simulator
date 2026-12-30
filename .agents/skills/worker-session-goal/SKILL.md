---
name: worker-session-goal
description: Use when carrying out an assigned Survival Simulator goal across a worktree, validation, review, and handoff.
---

# Worker session goal

The worker owns their goal, isolated branch/worktree, applicable validation, independent review/fixes and evidence-bearing handoff. For a standalone slice, the worker also owns PR publication and hosted CI through a green handoff. For a manager-assigned rolling batch, the worker hands reviewed commits to the manager and does not create a per-batch PR. The manager owns the rolling PR, combined review/checks and serialized merge.

## Routine owner-run work

An active owner goal authorizes its stated scope. Ordinary bounded Django tests, an owner-isolated disposable test helper, and routine local API, Run or provider work within that scope are BAU; they do not need separate manager clearance. Verify the helper identity, run one top-level test command per helper schema at a time, keep workloads finite, and clean only the exact owned helper. This local test-runner rule is not a global schedule across sessions. This does not override a goal or user/product instruction that excludes a test, API, Run, provider/model call or resource. Escalate only for unusual shared-resource pressure, cross-session impact, credential/access changes or an explicit user/product boundary.

## Establish the actual goal

In your own thread, call `goals__get_goal` before task-specific inspection or worktree creation. If none exists and the assignment is authorized, create one and verify the returned status and objective. Do not create a second goal when an unfinished goal exists. Report the actual result and mirror it on the owner card. A chat assignment or card heading does not create a goal.

Keep the card at `roadmap-coordination/sessions/session-N.md`, regardless of roadmap stage. Read and preserve its existing history. Build a complete validated replacement in a temporary sibling, inspect the diff, then atomically replace the live card. If a write is uncertain, stop and recover from verified history rather than recreating it silently.

See [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md) for lifecycle and handoff policy.

## Work in an isolated branch

Use an isolated branch/worktree based on current `main` by default. Use an accumulation head or particular dependency commit only when the slice has a concrete dependency that cannot reasonably wait for a main cut, and state that dependency. Refresh the assigned JIT against the branch actually being changed. Do not rebase merely because a disjoint accumulation head advanced. File overlap is merge order, not a blocker; continue independent implementation and report exact interfaces, conflicts and dependencies. Before claiming blocked, identify the specific operation or acceptance case that cannot proceed, check for a safe in-goal contract, and provide the owner and exact clearing event.

At the first substantive commit of a successor slice, apply [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody) to in-scope plans and other planning artifacts. Retain them through their completing PR; retire only after refreshed main contains both the artifact and its promoted durable content and its full scope is complete or explicitly abandoned.

For plan-driven work, use checkboxes for implementation and applicable validation work, and update completed items in the same PR that delivers them. Preserve unresolved and conditional scope. Keep final review, hosted checks and merge as GitHub PR records rather than plan checkboxes; do not check them early or open a follow-up PR solely to close delivered work. See the [plan custody policy](../../plans/README.md).

Use [parallel work and unblocking](../../docs/collaboration/parallel-work-and-unblocking.md). For owner-isolated setup/cleanup or an actual shared-resource conflict, use [owner-isolated resources and cleanup](../../docs/collaboration/owner-isolated-resources-and-cleanup.md) and the [local simulation operations skill](../local-simulation-operations/SKILL.md).

## Validate, review and publish

Run applicable local checks for the standalone PR or rolling batch. For a rolling batch, choose focused local validation from the changed contract and actual intervening delta; do not rerun a complete local suite solely because unrelated accumulation work advanced. A setup failure is not behavioral test evidence. The manager obtains full required hosted checks on the final combined accumulation head. Fix every required failure before handoff or publication.

Obtain a fresh independent read-only review of the exact frozen final diff. Before reviewing, the reviewer reads root [`REVIEW.md`](../../../REVIEW.md) and the active plan. Fix findings, rerun relevant validation, and obtain a fresh review of the corrected head. For a standalone slice, publish a focused draft PR, then keep it draft until applicable local checks, fresh exact-head review, and all four required hosted checks (`Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`) pass on that exact head. Only then make the one-way ready transition; monitor the existing run and fix every failure before handoff. For a rolling batch, deliver the exact commit chain, base, scope, interfaces, fresh review result, applicable local evidence, limitations and resource disposition to the manager. After any source, contract or test-meaning change, refresh review and relevant validation.

Use [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md) and the [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).

## Handoff and close

Hand off only a PR with exact base/head, fresh exact-head review PASS, applicable local results, all four passing hosted-check URLs, limitations and accurate resource state. The manager verifies and performs serialized integration. Complete the goal only when its deliverable, including any explicitly included blocker handoff, is achieved. The roadmap slice remains blocked after a blocker handoff.

Use [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md). Before any peer message, use the fresh roster/list/metadata/same-ID/send check in [thread routing and communication](../../docs/collaboration/thread-routing-and-communication.md). Ordinary progress goes to the manager thread.
