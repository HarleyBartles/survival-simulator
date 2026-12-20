# Parallel work and unblocking

## File overlap is merge order

Use isolated short-lived branches/worktrees from current `main` by default. A shared source file or text conflict is not by itself a blocker: continue independent implementation and let serialized integration resolve the merge. Record overlap and a likely merge order so owners can refresh and reconcile after integration. In a manager-owned rolling stream, the manager resolves ordinary conflict and plan overlap; the owner is involved when resolution changes domain behavior, a contract, ownership or test meaning. An owner may depend directly on the accumulation head only for a concrete dependency that cannot reasonably wait for a main cut.

## Find the actual dependency

Before pausing a session or changing its slice to blocked, name the exact next operation or acceptance case that cannot proceed. Classify the obstacle:

1. File overlap or merge order.
2. Missing semantic contract or artifact.
3. User product decision.
4. Shared resource or authorization boundary.

For a missing contract, inspect whether the assigned owner can define, implement and validate the smallest source-grounded contract in the same goal. If not, identify the producer, consumer operation, exact missing artifact and observable clearing event. Do useful work outside that dependency while it is pending.

If a broad roadmap-stage gate blocks unrelated work, split it into independently useful slices and reassess the dependency graph. Keep stages ordered only where the source contract truly requires it.

An environment created for another worktree is owner-isolated, not a shared resource. Its existence or activity does not block this session from setting up its own environment, running its own tests, using configured providers, or running an in-scope simulation. The manager coordinates a single-run window only for evidenced shared-resource pressure or a measurement that must be isolated from concurrent work. Block only the exact operation affected by a real collision or that manager-coordinated exception; continue unrelated work.

## When a session is genuinely blocked

A session is blocked only when no useful authorized work can proceed safely. Pending review, ordinary findings, CI failure, an isolated file collision or a merge wait is work or merge order, not a reason to stop the owner.

For a goal that includes the alternate blocker-handoff deliverable, collect two consecutive verified observations of the same external blocker with no meaningful progress between them. Include what the owner tried, why no useful independent work remains, the responsible owner and exact clearing event, the exact branch/artifact/resource state, and a recommendation for replacement work or idle. Do not mark the underlying roadmap slice complete. Follow [session goals and ownership](session-goals-and-ownership.md) for reset and goal-status distinctions.

## Design decisions

When a product decision is needed, write the question, evidence, options and recommendation into the shared open-design-questions record. Treat an accepted recommendation as a revisable working default when coordination policy allows; do not invent a decision or silently turn a proposal into implementation authorization. Route the question through the [shared records guide](shared-records-and-dashboard.md).

## Procedure

Use the [assign and unblock a session playbook](../../playbooks/collaboration/assign-and-unblock-session.md) for live dependency triage and reassignment.
