# ADR-0080: Let an arriving guest ask reception for saved meal hours

- Status: Accepted
- Date: 2026-12-26
- Amended by: [ADR-0086](0086-v3-guest-meal-opportunities.md)
- Supersedes: None
- Amends: [ADR-0012](0012-record-observed-co-presence-as-causal-events.md), [ADR-0071](0071-v3-scheduled-guest-arrival-and-check-in.md)

## Context

Definition-9 first-hotel Runs already seed meal-service schedule Evidence for in-house guests and receptionists. Completed check-in automatically communicates the receptionist's schedule fact to the arriving guest. Before check-in, the newly arrived guest has no such Evidence. The receptionist already knows the Run's saved schedule, and guest meal choices use only owner-scoped schedule Evidence when it is relevant.

The user selected a direct guest-to-receptionist question as the next Stage 7 communication journey. The guest asks in person about restaurant meal hours before check-in. The receptionist may answer or decline. The answer must preserve the fact's source and owner-specific delivery without adding a board, phone, broadcast, free-form claims or invented interaction.

## Options considered

- Put the schedule directly in every arriving guest's packet. This would make the source person's answer unnecessary and grant the fact before communication.
- Automatically deliver the schedule whenever a guest arrives. This duplicates the existing completed-check-in delivery and removes the new recipient and sender choices.
- Let the guest ask and the co-present receptionist choose whether to answer. This models both people's agency and allows the existing exact schedule fact to be transferred only when communicated.

## Decision

For the next versioned first-hotel definition/ruleset, an arrived unassigned guest who lacks owned meal-service schedule Evidence may choose to ask a named eligible receptionist who is physically present with them in the lobby and already owns the current Run schedule fact. Applying the ask creates one durable request and source event. The selected receptionist receives a separate answer-or-decline choice at that same logical time, while still present, eligible and not engaged in another check-in service.

Answering communicates the receptionist's exact saved Run schedule. Create recipient-owned `reported` Evidence for the guest, linked to a response event that records the sender, recipient and communication time and causally links to the guest's request. The reported schedule is available only to that guest's later relevant meal choices and personal history. Decline or loss of recipient eligibility communicates nothing. Do not automatically transfer the request to another receptionist.

An ask or answer does not start check-in, assign a room, order a meal, reveal private staff state or create a natural-language claim. The existing automatic room and meal-hours delivery on completed check-in remains unchanged. Existing manager/deputy staff-work offers retain their explicit remote-contact contract. Boards and broader announcement delivery are outside this decision.

## Consequences

- Meal hours enter the guest's knowledge only through an existing initial fact, this explicit answer, or the existing completed-check-in communication.
- Request, response and Evidence writes require one fenced, atomic and idempotent Run lifecycle with source-linked history.
- The receptionist's decline and eligibility remain private. If the receptionist declines or becomes unavailable, no response event or recipient Evidence is created; the guest has no new meal-hours knowledge to project.
- The behavior is version-gated. Older definitions and historical Runs retain their existing packet and communication behavior.
- Tests may prove reachability, privacy and recovery; controlled test behavior is not evidence of natural request or answer frequency.

## References

- [ADR-0012: Record visible co-presence as person-specific event observations](0012-record-observed-co-presence-as-causal-events.md)
- [ADR-0071: Schedule v3 guest arrivals and make room assignment personal knowledge](0071-v3-scheduled-guest-arrival-and-check-in.md)
- [V3 Guest-to-Receptionist Meal-Schedule Communication Implementation Plan](../../.agents/plans/v3-guest-reception-meal-schedule-communication.md)
