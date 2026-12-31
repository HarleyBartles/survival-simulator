# ADR-0078: Let managers and deputies offer existing v3 demand work

- Status: Superseded by [ADR-0095](0095-v3-engine-driven-management-work-dispatch.md)
- Date: 2026-12-26
- Amended by: [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md), [ADR-0094](0094-v3-location-agnostic-manager-work-offers.md), [ADR-0095](0095-v3-engine-driven-management-work-dispatch.md)
- Supersedes: None
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md), [ADR-0070](0070-v3-decision-scoped-supervisor-context.md)

## Context

First-hotel v3 has several real demand-backed work lifecycles, including seated meal preparation, waiting check-in service, and due room cleaning. Workers can already receive those tasks through their role-specific decision paths, but managers and deputies cannot offer a specific outstanding task to a chosen qualified worker. The user has directed that managers and deputies know outstanding work and waiting guests and can immediately contact all staff to ask them to take specific work. Contact should be reliable and immediate in this slice, without introducing phone, radio, conversation, or delivery-failure mechanics.

The existing organizational decisions keep role identity, reporting, trust, task eligibility, and private worker state separate. The offer must preserve that separation while recording what the manager knew, what the recipient was told, what the recipient chose, and what the task engine then did.

## Options considered

- Limit the manager to direct reports and require department leads to relay offers. This follows the earlier reporting example but conflicts with the user's direction that managers and deputies can contact all staff and adds a relay process not needed for the current simulation.
- Create a separate managerial task lifecycle. This makes delegation clear but duplicates task ownership, timing, recovery, and domain rules already held by the kitchen, reception, and housekeeping operations.
- Use an immediate, typed offer that references one existing domain task and one recipient, then dispatch an accepted response through that task's existing handler. This adds a small cross-domain offer record and packet contract while retaining each domain's authoritative task mechanics.

## Decision

In supported first-hotel v3 Runs, the hotel manager and deputy manager may choose to offer one specific existing demand-backed task to any staff member who is qualified for that task. Direct-supervisor relationships do not restrict which staff member may be contacted. Managers and deputies receive the operational facts needed to choose an outstanding task and recipient, including the known work and waiting-guest need. Their choice context may contain stable staff identity and job facts but must not expose unrelated coworkers' needs, health, live location, activity, private beliefs, or observations.

An offer is immediately delivered at the current simulation time. It names its sender, recipient, task, and communicated need. It does not assign ownership or start work. The named recipient receives only the facts communicated by that offer, retains applicable personal choices, and chooses to accept or decline. A decline is durable for that recipient and task and leaves still-valid work available to other qualified staff. The offer and response retain causal links to both decisions and the task outcome.

When the recipient already has a due personal choice, that choice is resolved first while the delivered offer remains pending. The offer response is frozen after the personal choice, so the offer cannot replace or hide a currently due need.

On acceptance, the Run-locked handler rechecks that the demand is still live, the recipient remains qualified and able under their current scheduled or voluntary commitment, and the domain's existing physical, access, travel, interruption, and recovery prerequisites still hold. Scheduled work remains `shift_duty`; off-shift help remains `voluntary` and cannot count as scheduled coverage. A stale or conflicting response records an unavailable outcome without partially starting work. First-hotel definitions 8/ruleset v6 and 9/ruleset v7 enable this workflow; definitions 1 through 7 retain their persisted behavior.

A break can support an offer only as voluntary help when the task permits voluntary participation and the owning domain still considers the worker able to start. A break never becomes scheduled duty through an offer. Protected or otherwise non-interruptible breaks remain unavailable.

For this slice, the offerable tasks are existing seated meal orders, waiting or paused guest check-ins, and due room-cleaning obligations. Managers and deputies do not create new tasks through this offer path. Reliable immediate delivery is an explicit simulation abstraction; physical communication devices, conversations, and delivery failures remain separate future work.

## Consequences

- The v3 offer record must reference a typed domain task identity, persist the communicated facts and sender/recipient decisions, and survive worker replacement from SQL state.
- Each existing domain continues to own demand, assignment, physical movement, timing, task progress, and completion. The shared offer layer coordinates choices and provenance without becoming a second work engine.
- Definitions 8 and 9 preserve definition 7's supported behavior while adding manager/deputy offers; earlier Runs are not rewritten.
- Tests must cover individual declines, stale and simultaneous acceptances, privacy boundaries, scheduled versus voluntary commitment, and restart recovery. A live model acceptance is not a release gate; deterministic tests and recovery evidence establish the mechanics.
- The reliable all-staff contact abstraction broadens the earlier direct-report offer example for this v3 slice without making reporting lines, trust, or access equivalent.
