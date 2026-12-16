# ADR-0045: Add consent-based co-allocation of staff sleeping rooms

- Status: Accepted; amended by [ADR-0047](0047-temporary-staff-room-time-sharing.md) for temporary sleeping-place handover
- Date: 2026-12-14
- Supersedes: None
- Amends: [ADR-0042](0042-exclusive-staff-room-allocation-and-sleep.md)

## Context

ADR-0042 grants one staff member an exclusive personal sleeping room through an informed reception request. A fixed supply of staff rooms can leave an otherwise eligible person without a place to sleep. Sharing changes another person's private room and sleeping entitlement, so vacancy, role, presence or an operator's view of hidden allocation state cannot substitute for the current holder's consent.

The first comparison is intentionally controlled: the existing 100 guests and 12 staff, with six designated staff rooms, at most two holders per room, and two sleeping entitlements per designated room. The ordinary scenario remains unchanged. The setting is opt-in per run and stores the exact integer `staff_room_count`; any rooms-per-staff ratio is derived. The six-room case is an experiment input, not a permanent staffing or hotel policy.

## Options considered

- Keep every staff allocation exclusive. This preserves current behavior but offers no controlled way to evaluate whether a willing current holder will share an available sleeping place.
- Add time-sharing, bed assignment or automatic transfers. These add schedules, identity-level sleeping spaces or involuntary changes beyond the first consent question.
- Allow a holder-approved co-allocation with a private relay, while keeping each person's grant and sleeping entitlement independent. This tests the bounded sharing question while preserving the current permission and release model.

## Decision

Keep exclusive allocation as the ordinary rule. In the opt-in six-room run, reception may propose adding one eligible staff requester to an occupied designated room with capacity for a second personal sleeping entitlement. A pending proposal does not reserve capacity. The service captures the current holder set and each run-owned allocation generation; it creates a co-allocation only after every captured holder accepts and the engine atomically revalidates the grants, requester, room and capacity. A decline, timeout, stale generation or consumed capacity prevents a partial grant. Each person retains an independent allocation and may release only their own grant under ADR-0044.

The requester opts in to the possible sharing terms without seeing hidden room, holder or availability information. Each current holder receives a named proposal and terms only in their own next natural decision packet. Delivery does not wake a person or create a decision. Each holder has 900 simulated seconds from persisted delivery to respond. Undelivered proposals remain non-reserving and end as not completed when the run finishes; there is no separate delivery deadline.

The requester sees only aggregate status until unanimous approval. After approval, the requester receives the room and one personal sleeping entitlement, without a bed identity. Holders see only their own proposal and aggregate completion status; they do not see another holder's response. Relay rows are dedicated run state, not global `WorldEvent`, `Evidence` or history events. Existing operator diagnostics remain unchanged and may expose stored packet data; this decision does not create character/user authentication or selective diagnostic redaction. Existing Stage 3 notice selection, knowledge, causality and wake behavior remain unchanged.

## Consequences

- The opt-in run can compare six private rooms with up to six two-person grants while preserving the ordinary scenario and current exclusive grants.
- Delivery, private responses, aggregate outcomes, captured generations and deadlines must survive reconstruction and exact observation-cap continuation without waking people, reserving a place or replaying a stale response.
- The 900-second window and six-room arrangement are initial experiment settings, not calibrated preferences. Stage 6 may compare other population and room-count configurations.
- The separate temporary between-shift sleeping-place transfer is defined by [ADR-0047](0047-temporary-staff-room-time-sharing.md). Physical bed identity, late-sleeper handover, external wake delivery and person-authorized operator APIs remain outside this decision.
- The ADR describes accepted architecture; implementation status is tracked by the [Stage 2 roadmap](../../.agents/roadmaps/version-two/roadmap.md) and [implementation JIT](../../.agents/plans/version-two/02i-staff-room-coallocation-implementation.md).
