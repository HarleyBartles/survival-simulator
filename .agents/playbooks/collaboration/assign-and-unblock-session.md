# Assign and unblock a session

## Use when

The manager is assigning roadmap or queued work, a worker reports a blocker, or the next owner assignment must be chosen.

## Compose

- Manager procedure: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Canonical policy: [session goals and ownership](../../docs/collaboration/session-goals-and-ownership.md), [parallel work and unblocking](../../docs/collaboration/parallel-work-and-unblocking.md), [shared records and dashboard](../../docs/collaboration/shared-records-and-dashboard.md), and [thread routing](../../docs/collaboration/thread-routing-and-communication.md).
- Live truth: fetched main roadmap/feature map, manager queue, work-slice register, roster, owner card, goal tool, GitHub PR/branch state, and resource ledger as applicable.

## Steps

1. Read the manager queue and the current roadmap/feature map. Pick a dependency-ready item using urgency judgment; separate a worker-owned deliverable from manager follow-through.
2. Refresh the roster and session list. Verify candidate owner's actual goal, current branch/worktree, active PR and resources. Do not infer idle from silence or a missing card entry.
3. For a blocker, name the exact operation or acceptance case that cannot proceed. Classify it using the unblocking guide. File overlap means isolated work plus merge order; it does not stop the owner. Check if the owner can produce the missing smallest contract within the current authorized goal. Continue independent safe work.
4. If assignment is authorized and the owner is free, send the bounded objective to the exact verified thread. Include deliverable, success/stop criteria, dependencies and clearing event, touched-file boundary, resource limits, next checkpoint, and blocker-handoff alternative where the goal supports it.
5. The owner must verify/create the actual goal in their thread before task-specific inspection or worktree creation. Check the actual tool result and owner-card checkpoint. Update the manager queue for manager-owned follow-through; update the work-slice register only when lifecycle, dependency or evidence changes. Do not mirror routine owner goal/status transitions there.
6. Verify the dashboard Sessions and Stages views render the owner-reported assignment and any queue update without warnings. Update work-slice rows at meaningful slice lifecycle, dependency or evidence changes.

## Stop condition

The assignment is complete when actual goal state and owner-card checkpoint are verified, any necessary manager-owned queue or lifecycle/dependency/evidence update is recorded, and the dashboard shows the available state correctly. Routine assignment and status changes do not require a duplicate work-slice edit. A genuine blocker handoff identifies the exact responsible owner and clearing event; it does not complete the roadmap slice.
