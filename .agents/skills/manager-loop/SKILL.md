---
name: manager-loop
description: Use when coordinating Survival Simulator sessions, shared roadmap state, dashboard assignments, resources, or pull request integration.
---

# Manager loop

Use this skill when managing parallel Survival Simulator sessions. The manager coordinates shared status and integration; each session owner controls their own goal and worktree.

## Check current state

At meaningful checkpoints, inspect the current `origin/main` roadmap and feature map, the shared roster and resources, each current owner card, actual goal-tool results reported by the owner, live thread/model status, branch/worktree and PR state, and active resource custody. A thread marked active is not proof of an active goal. If shared records disagree with live state, reconcile them before consequential action.

Refresh the dedicated main checkout with `git fetch origin main` before reviewing the dashboard or admitting a PR. Do not switch, reset, or clean another owner's worktree.

## Route messages to the intended session

Before assigning work or sending any cross-session message, refresh the live Codex session/thread list. Match the intended session title and owner to the current exact thread ID, then read that target thread's metadata to confirm its title and ID before sending. Pass only that verified thread ID and confirm the send result names the intended destination. Never infer a recipient from a roadmap stage, owner-card name, ordinal, stale card/message or copied thread ID. If the target is ambiguous, send the question to the verified manager thread or ask instead of guessing. Keep ordinary progress reports in the manager thread; message a peer only for a concrete dependency handoff authorized by the assignment.

## Assign and unblock work

Only send a new bounded assignment when explicit user/system authorization exists. First confirm the owner has no unfinished goal, or that the existing goal has genuinely completed. Set a concrete deliverable, success condition, stop condition, next checkpoint, dependency owner/clearing event, file boundaries, and resource limits.

Before leaving a session idle or calling its work blocked, perform dependency triage. Classify the obstacle as (1) file overlap or merge order, (2) a missing semantic contract or artifact, (3) a user decision, or (4) a shared resource. File overlap alone is not a blocker: owners work in isolated branches and the merge queue resolves conflicts. For a missing contract, identify the exact consumer operation or acceptance case that cannot proceed and inspect whether the assigned owner can define and implement the smallest source-grounded contract in the same goal. Include that producer work when it is authorized and safe; otherwise name the responsible producer and the exact artifact and evidence that clears the dependency. If a roadmap-stage gate blocks unrelated work, split it into independently deliverable slices and propose the dependency change instead of holding the whole stage. A genuine blocker exists only when no useful authorized work remains that can proceed safely. Keep unrelated source work moving while a decision or resource is pending.

Size the goal around a complete meaningful slice, not the next administrative step. When the implementation is authorized and its dependencies are ready, the default goal runs from exact-main JIT refresh through implementation, relevant validation, owner-owned independent subagent review, fixes and fresh re-review until green, and a draft PR handoff. Do not end a goal at “write the JIT,” “publish the plan,” or “open the PR” when the same owner can proceed through the implementation under the approved contract. Do not create separate publication-only goals for work already in the same authorized slice. Planning-only or audit-only goals are appropriate when the user requests them, a genuine product/source decision is required, or an external dependency prevents implementation; state that reason and a concrete clearing event. A pending review, ordinary findings, or fixes is work within the current goal, not a stop condition.

Do not create an owner goal solely for a merge receipt, fast-forward, routine status reconciliation, or other seconds-long administration. Fold the sync into the next substantive assignment when the owner needs it, or handle manager-owned integration bookkeeping directly. Before leaving a session idle, record that dependency triage found no useful authorized slice and state what future event or decision could create one.

If a useful scope extension arrives while a goal is active, send the authorized addendum to the owner in that thread and keep the same goal active through the full deliverable. If the goal tool has no objective-edit operation, do not claim the recorded tool objective changed; have the owner mirror the authorized addendum on the card and keep both facts visible. Do not close a short goal merely to create a second goal for the next contiguous phase.

The owner creates the actual goal in their own thread. Ask them to call `goals__get_goal`, then `goals__create_goal` if no unfinished goal exists, and report the successful result. Verify that tool result and the owner-card mirror. If no useful authorized work is ready, leave the session idle without a goal.

If the goal tool refuses a new goal, keep the exact objective/status/error and recovery options on the manager record. The owner continues only already-authorized work. Check current tool recovery capabilities for blocked goals. Use a supported manager-side recovery operation if available; otherwise tell the user which session needs its goal cleared or resumed. After recovery, send the authorized replacement assignment and verify the owner creates the new goal. Do not create a false completion or blocker to make room for another goal.

## Keep the dashboard current

The dashboard's session assignments come from `roadmap-coordination/work-slices.md` in the shared coordination directory, not from live goal-tool or GitHub queries. This is operational manager-maintained data, not tracked product roadmap content. Update it directly after verifying a state change; routine assignment/status refreshes do not need a repository commit or PR. Its 30-second page refresh rereads the shared file and rendered data. It does not query the goal tool, fetch `origin/main`, or synchronize the register.

At each manager checkpoint, compare `work-slices.md` against every rostered session's actual goal-tool status, owner card, live work, and PR. Add or update the current row when a session is assigned, its goal or scope changes, a handoff occurs, it becomes blocked or idle, or its PR opens, changes state, merges, or closes. Include the stable slice ID, stage, current goal/status, assigned session and owner card, exact evidence or PR reference, blocker/clearing event, and UTC verification time. Retain completed rows as history, but never leave completed or superseded work presented as current. For an idle session represented by a current row, set goal status `idle`, keep the session and owner card, and state that no active goal exists. Use `unassigned` for ownerless work. The Sessions view renders idle rows under their owner; its no-slice message means assignment is unverified, not proof of idle. Do not infer current work from a card heading or stale PR field.

After every merge, fetch and fast-forward main, update `work-slices.md` directly for any changed operational assignments, reconcile durable roadmap/feature-map/resource records only when scope or evidence changed, then verify the rendered dashboard shows the merge SHA and expected session assignments. At other meaningful checkpoints, open the Sessions view and verify that active goals appear under the right rostered owner, idle rows appear as idle, and no completed goal is presented as current. If an active goal is missing from the dashboard, update the shared register immediately. Dashboard code or durable product-policy changes still follow the normal reviewed repository workflow.

Keep the Sessions view focused on each session's current assignment and a clear working, blocked, assigned, or idle state. Update the register at meaningful assignment and handoff milestones, not for every simulation boundary, provider attempt, or other operational micro-step. Keep detailed evidence and runtime telemetry in owner cards and the resource ledger. Show assignment freshness compactly so the user can tell when the manager last checked it.

The manager owns this reconciliation. Owners keep their own cards current and report tool results; the manager does not hand-edit owner cards to simulate activity.

## Groom the next queue

While sessions make progress, use manager downtime to inspect the roadmap and completed handoffs for dependency-ready follow-up work. Maintain a short, source-checked queue of end-to-end candidates for sessions nearing handoff: each candidate states user value, exact deliverable, likely files/resources, required authorization, real semantic dependencies and their clearing evidence, and whether it can proceed in parallel. Reassess broad stage gates when an independent slice can move sooner. Clarify product decisions early and use open-question recommendations as revisable defaults when the coordination rules allow. Do not keep a session busy with repeated planning, publication, sync, or review-only goals when the next implementation phase is already authorized and dependency-ready. Write only a bounded candidate or working proposal until it is explicitly authorized; do not turn backlog grooming into an unassigned implementation or keep sessions busy with low-value tasks. Check session capacity and file/resource boundaries before routing the next goal.

## Integrate changes

Keep shared ownership explicit and PR integration serialized. Admit one exact-head-reviewed PR at a time. Verify the owner-owned fresh GPT-6 Luna/medium subagent review, focused validation, and resource state. For PRs targeting `main`, after owner confirmation and focused checks, mark the PR ready for review to start the hosted `Django tests` and `Frontend checks`; this transition is not merge-queue admission. Then inspect GitHub and confirm both checks passed on the exact current PR head SHA, verifying the check runs/statuses yourself even when the owner reports success. A successful check on an older head does not count. Missing, pending, skipped-on-ready, or failing checks are not merge-ready. Draft PRs skip CI jobs, and converting back to draft cancels in-flight checks. If the PR enters GitHub's merge queue, verify the same required checks pass again on the merge-group commit before merge. Admit or merge only after required checks are green, then fetch, fast-forward main, reconcile shared status/dashboard, and notify only affected owners. Do not claim roadmap completion from a draft PR or owner-card statement alone.

For each owner goal's independent review cycle and blocker handoff rules, see the [worker session goal skill](../worker-session-goal/SKILL.md). For shared conventions and record locations, see the [coordination guide](../../coordination/README.md).
