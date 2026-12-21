# ADR-0059: Preserve and recover active housekeeping work at daily rollover

- Status: Accepted
- Date: 2026-12-21
- Supersedes: None
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0040](0040-category-level-housekeeping-work.md)

## Context

ADR-0040 establishes durable room-specific housekeeping obligations, deterministic choice/claim, private room visits and access revalidation. Daily demand generation at 06:00 currently replaces unfinished work. A cleaning Activity can already be in service when that generation event occurs. Replacing it loses progress and can create a second obligation. Pause, release and failure also need distinct treatment: a pause is an interruption, not evidence that a worker deliberately abandoned the task; a release is a voluntary D1 choice; and a physical failure has a persisted actor and cause.

`StaffTask` stores owner, status and an expiry horizon. Its linked `Activity` stores current service timing and durable terminal/interrupted state. The Run's SQL transaction and causal events are authoritative; the SimPy process and runtime state are rebuilt projections. These existing facts can represent continuity without a schema addition or a second task-attempt model.

## Options considered

- Keep replacing all unfinished work at each 06:00 boundary. This is simple but discards a running cleaning operation's progress and can duplicate work after same-time completion.
- Preserve only one running rollover, then return to replacement on a later cutoff. This creates an arbitrary cutoff and does not settle pause, release or physical failure.
- Preserve running work, close unresolved pause at cutoff, and make voluntary release or a supported physical failure available through ordinary D1 eligibility. This retains distinct task, Activity, choice and failure facts without inventing another attempt ledger.

## Decision

At a 06:00 housekeeping generation boundary:

1. A guest-room cleaning task with its owner's linked Activity already running in the service stage continues as the same task, owner and Activity across successive daily cutoffs. The unchanged cleaning deadline is the Activity's original `due_at`; preserve it and service progress. `StaffTask.expires_at` is a separate task-availability cutoff, not the cleaning deadline, and advances to the next 06:00 boundary. This permits voluntary release after a rollover to leave the single obligation available without changing the Activity deadline.
2. A same-time cleaning completion is processed before demand reconciliation. Its completion event counts on the new day and suppresses a duplicate task for that room in the same daily generation window.
3. A paused task may be resumed by its current owner through the existing voluntary choice before its cutoff. If still paused at cutoff, close that obligation and clear ownership. Preserve its interrupted Activity as history. Generate one replacement only if current occupancy or covered use establishes demand.
4. Voluntary release keeps the old interrupted Activity. If its task horizon is open and current occupancy or covered guest-use history establishes demand, keep the one obligation available for ordinary D1 eligibility, knowledge, route, access and schedule checks; acceptance creates a new full-duration Activity. If demand is absent, close the obligation in the same transaction with `housekeeping_clean_missed`, reason `voluntary_release_no_demand`, actor `[releaser.code]`, and `causal_event_sequence` pointing to the immediately preceding RELEASED event. Do not add failure-specific fields. The task becomes EXPIRED with no owner, and the old Activity remains INTERRUPTED. If the task horizon is already closed, it remains expired and is not reoffered. The old worker's Activity is never resumed by another worker.
5. A staff-task Activity failure retains its failed Activity and causal actor/cause. For the currently supported physical locked-door trip failure, make the one obligation available to ordinary D1 review only while current occupancy or covered guest-use history establishes demand. If demand is absent or history cannot prove use, close the obligation with a failure-linked missed event and preserve the failed Activity. Normal route, access, knowledge and schedule checks continue to suppress infeasible choices. Do not automatically retry. Unknown failure causes do not become available work without an explicit rule.
6. An already-running service continues across cutoff regardless of current demand. Unfinished non-running work (paused, released or failed) closes when no current demand exists. Do not create a replacement when demand is absent. Repeated processing of one cutoff is idempotent and leaves at most one nonterminal room-cleaning obligation.

All changes remain within the caller's fenced Run transaction and existing event order. Room-visit requests, consent, private responses, access, cancellation, and causal history retain their existing contracts. SimPy processes are reconstructed from committed SQL. No engine-local rollover marker, generic work bus, independent runtime, kitchen preparation attempt, automatic cross-worker resume, schema field or API contract is introduced.

## Consequences

Running cleaning keeps its actual service progress through daily demand boundaries. Task availability/expiry remains separate from the running Activity deadline. Paused work closes at cutoff unless the owner resumes it first; released or physically failed work remains visible as one ordinary, eligibility-gated obligation only while demand remains. A no-demand release closes with `housekeeping_clean_missed` causally linked to RELEASED, while a no-demand supported failure closes with failure-linked history. Failed and interrupted Activities remain historical evidence. Demand generation must reconcile existing obligations before deciding whether to create new ones, including rooms with no current demand; an already-running service continues irrespective of that demand. Focused tests must cover exact-time completion ordering, repeated cutoff, release, failure feasibility, no duplicates, SQL reconstruction and transaction rollback.

This policy is specific to housekeeping. It does not adopt kitchen attempt, timer, resource-slot or takeover semantics.
