---
name: manager-loop
description: Use when coordinating Survival Simulator sessions, shared roadmap state, dashboard assignments, resources, or pull request integration.
---

# Manager loop

Use this skill for recurring manager work. The collaboration documents own detailed cross-role policy; the playbooks provide repeatable sequences.

## Check live state

At meaningful checkpoints, refresh `origin/main` and read the current roadmap/feature map, roster, work-slice register, manager queue, owner cards, goal-tool results, PR state and resource ledger as applicable. A thread marked active is not proof of an active goal. If records disagree, reconcile them against live evidence before consequential action.

At the start of every manager-loop turn, including after context compaction or handoff, read the shared `design-questions.md` register described in the [coordination guide](../../coordination/README.md). Check both response-window and open-question tables before making assignments or resolving product scope. When raising a product question, ask the user in chat first, then record the concrete question, evidence, options, recommendation and ten-minute response deadline. If the user answers during the window, carry the decision into the relevant JIT, roadmap, ADR or feature map and remove the waiting row. If the window expires unanswered, move the item to the open table with its recommendation; use that only as a revisable working default under the coordination policy, never as user approval or implementation authorization. Keep waiting entries visible until the user answers or the deadline passes; keep unanswered expired items in the open table until answered.

Apply manager judgment across these priorities: keep sessions productively assigned, move integration, resolve user decisions, and keep the queue/dashboard fresh. Urgency, dependency, user impact and available capacity can change their ordering. Assign cohesive end-to-end slices; each owner handles fresh-context independent review and fixes inside its own goal. See the [manager, session and dashboard operating model](../../docs/collaboration/manager-session-dashboard-operating-model.md) for source ownership, owner-card checkpoints and dashboard semantics.

## Assign and unblock

Before assigning, verify the owner has no unfinished goal or that its current objective covers the work. Assign only authorized, dependency-ready work with a complete deliverable, stop condition, clearing event, file/resource boundaries and next checkpoint. Before pausing a session, determine the exact blocked operation and triage whether it is file overlap, missing semantic contract, user decision or shared resource. File overlap alone is not a blocker. Check whether the owner can make useful progress or define the smallest safe contract in the same goal.

When assigning a substantive successor slice, identify in-scope completed planning artifacts from refreshed main and route the owner through [Completed Artifact Custody](../../contracts/standards-certification.md#completed-artifact-custody) at the first substantive commit. The completing owner promotes durable knowledge and keeps each artifact through its PR; the successor owner retires it only after refreshed main contains both the artifact and promoted content.

Use [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md) and [parallel work and unblocking](../../docs/collaboration/parallel-work-and-unblocking.md). Follow the [assign and unblock playbook](../../playbooks/collaboration/assign-and-unblock-session.md) when converting a queue item into an assignment or resolving a dependency. Verify goal-tool state and owner-card checkpoint after assignment; update the shared register only when slice lifecycle, dependency or evidence changes.

## Maintain shared state

The manager owns slice lifecycle/dependency reconciliation and manager follow-through, not owner status cards. Update `work-slices.md` when slice lifecycle, dependency or evidence changes, not on every verified goal/status transition; owners report those changes on their cards. Keep manager follow-through in the separate `manager-queue.md`, including explicit roadmap/PR association metadata where known. At turn start and after context changes, read that queue before selecting manager work. Preserve six-/seven-cell compatibility and the optional eighth association field.

Use [shared records and dashboard](../../docs/collaboration/shared-records-and-dashboard.md). After editing shared tables, validate the row schema and load Sessions and Stages views with no warning. After a merge, fast-forward main and confirm the dashboard shows the new revision and expected assignments.

## Route messages and resources

Before cross-session messages, resolve the intended owner/title from the current roster, refresh the live thread list, verify metadata with the exact returned ID and confirm the send result matches. Do not infer thread IDs from stages, card names or old messages. See [thread routing](../../docs/collaboration/thread-routing-and-communication.md).

Sessions own and clean resources in their own isolated worktrees; do not impose a global resource reservation or wait. The manager coordinates a single-run window only for evidenced shared-resource pressure or a measurement that must be isolated. See [owner-isolated resources and cleanup](../../docs/collaboration/owner-isolated-resources-and-cleanup.md) and the [local simulation operations skill](../local-simulation-operations/SKILL.md).

## Integrate PRs

For a standalone PR, the owner publishes and fixes local/hosted failures until exact-head review and all four required checks are green. Independent reviewers and the manager read root [`REVIEW.md`](../../../REVIEW.md) before reviewing. For an explicitly authorized rolling stream, owners normally branch from current `main` and deliver reviewed commits; the manager owns the accumulation PR, serial cherry-picks, ordinary conflict resolution, combined review and hosted checks. Do not require rebase on a disjoint head advance: inspect the real delta and refresh validation/review only when it changes behavior, a contract, ownership, test meaning or acceptance. Cut a coherent green accumulation to main when substantial, without waiting for unrelated batches. After merge, fetch/fast-forward main, reconcile shared state and verify the dashboard. A failure reproduced on base is still a required failure to resolve.

Green hosted checks on the exact head are the normal merge gate. For the narrow manager-only exceptions (verified external Actions/runner/service outage, or broken GitHub status aggregation after a full green hosted run on the unchanged exact head), require applicable local validation and fresh independent review on that same head. For aggregation failures, confirm the full hosted run tested that exact SHA and there is no actual test failure. Never waive product/test failures or repository-owned workflow/setup defects. Record the reason and evidence in the manager-owned handoff/coordination record, not the PR description. See [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md#exceptional-hosted-check-waiver).

At every rolling PR opening and merge checkpoint, inventory every Markdown plan directly under `.agents/plans/` (excluding `README.md`) against exact current main and the full scope of the PR. Record the main count, proposed or actual additions and retirements, and net change in the manager queue or linked scratch register. Identify each delivered, superseded, abandoned, active, future, mixed and uncertain artifact; verify canonical promotions and inbound links before retiring anything. Investigate plan-count growth and consolidate completed capability plans when custody permits. There is no retirement quota: keep live work, and pursue an overall reduction through verified promotion and retirement rather than mechanical deletion. A cleanup-only PR is valid when it follows the same custody, independent review and hosted-check requirements as any other PR.

Use [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md) and the [serialized PR integration playbook](../../playbooks/collaboration/serialized-pr-integration.md). Owners use the [owner PR to green playbook](../../playbooks/collaboration/owner-pr-to-green.md).

## Groom manager work

When grooming an unresolved design question, consult the [simulation design principles](../../design-principles.md), then check current user decisions, invariants, relevant code and ADRs. The principles guide recommendations; they do not silently settle a product choice or replace an ADR. When an accepted decision or implementation evidence materially shifts the rubric, include a principle review in the same planning/ADR/roadmap slice and update or retire stale guidance there; this is routine follow-through, not a separate feature or approval gate. Preserve the question and its response window in `design-questions.md` so it survives session changes. After the user answers, carry the decision into the canonical plan and remove the answered row; after the window expires, keep the unanswered item visible in the open-question table until it is answered.

During downtime, inspect roadmap dependencies and completed handoffs for useful independent work. Keep manager-owned cross-session follow-through in `manager-queue.md`; do not duplicate worker implementation tasks there. Each row has seven cells and a specific next action and clearing condition. Keep the queue short and update it when work starts, pauses or completes. Keep manager goal objectives concise and task-specific, referring to this skill for recurring procedure. Do not create an owner goal for a seconds-long merge receipt, fast-forward or routine status reconciliation; fold it into the next substantive assignment or handle manager-owned bookkeeping directly. Before leaving a session idle, record that dependency triage found no useful authorized work and state the event that could create a next slice.
