# ADR-0047: Transfer temporary staff sleeping-place grants by explicit handover

- Status: Accepted
- Date: 2026-12-14
- Supersedes: None
- Amends: [ADR-0045](0045-consent-based-staff-room-coallocation.md)

## Context

ADR-0045 permits a second staff member to receive an independent sleeping entitlement in an occupied staff room after the current holders privately consent. It does not transfer a holder's existing entitlement. Stage 2 needs a bounded way to compare whether a staff member can use an otherwise held sleeping place between shifts without assuming vacancy, waking the holder, or changing the holder's permission from a clock event.

## Options considered

- Keep co-allocation as the only sharing behavior. This preserves current permissions but cannot model one sleeping-place entitlement moving from one person to another.
- Transfer a place automatically at a scheduled shift boundary or on sleep completion. This can revoke permission while the holder is asleep or still using the room, and neither event proves the holder has deliberately released it.
- Add a separately consented, time-bounded proposal and an explicit natural-decision handover, while preserving the current grant until the holder is awake and physically outside. This records the actual permission change and does not infer physical departure.

## Decision

Keep room time-sharing opt-in and separate from ordinary staff accommodation and consent-based co-allocation. For the first controlled case, use six designated rooms for twelve staff, with sleeping capacity two and two stable, run-scoped logical sleeping-place slots per room. A slot is an abstract entitlement identity, not a physical bed. Persist the exact run-level `staff_room_count`; do not permit mid-run mutation. The ordinary scenario remains unchanged.

A fatigued, off-duty, unallocated staff member with the relevant policy knowledge may ask staffed reception about a place during their current half-open off-duty interval, ending at their next scheduled shift. The person uses the existing persisted reception inquiry, queue and service path. Create a proposal only after a `ReceptionServiceRequest` is persisted as delivered with its response event. A proposal reserves one successor designation, not the room, physical occupancy or access. Select among eligible active allocations deterministically by fewest prior proposals, then stable room code and slot ordinal.

Each holder receives only their named proposal at their next natural decision. A holder's silence has a 900 simulation-second response window beginning at persisted packet delivery. After holder acceptance, the requester receives anonymous terms and accepts or declines privately. The requester sees aggregate status until consent is complete; only then does the requester learn the place details needed for a possible handover. A declined, cancelled, expired, undelivered-at-run-completion or stale proposal never changes the incumbent allocation.

Consent does not grant access. After both parties accept, the holder may choose a separate handover only at a natural decision while awake and confirmed outside the room, before the proposed interval's exclusive end. Revalidate both people, the active allocation, slot generation, room sleeping capacity, and run state atomically. Transfer the existing allocation to the successor in the same slot and record one source-linked permission-transfer event and separate transfer history. The successor's temporary grant remains available through sleep and permitted shower/rest activity. The successor explicitly releases it or completes a later consented handover only at a natural decision while awake and outside. Shift boundaries, interval expiry, sleep completion and other clocks do not wake, transfer or revoke an active grant.

Relay requests, consent and private responses remain typed run state, not generic `WorldEvent` or `Evidence` facts. The transfer event contains only the source allocation and permission-change facts needed to explain the transfer. Existing operator diagnostic APIs remain unchanged; this is simulated-person packet privacy, not authenticated character-level HTTP authorization.

## Consequences

- The simulation can test a bounded between-shift handover while preserving the incumbent's room permission until an explicit validated choice.
- Stable logical slots, reservations, separate consent and transfer records, and exact deadline/observation-cap replay are required for reconstruction and idempotence.
- The 900-second response window and six-room/12-staff case are experiment inputs, not calibrated preferences or a permanent hotel policy.
- Physical bed identity, automatic or alarm-driven wake, shift-triggered transfer, and owner-authorized diagnostic APIs remain outside this decision.
- Implementation and remaining Stage 2 work are tracked in the [Stage 2 roadmap](../../.agents/roadmaps/version-two/roadmap.md) and [time-sharing JIT](../../.agents/plans/version-two/02j-staff-room-time-sharing-between-shifts.md).
