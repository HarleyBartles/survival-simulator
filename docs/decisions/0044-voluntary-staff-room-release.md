# ADR-0044: Let staff voluntarily release an exclusive room they no longer need

- Status: Accepted
- Date: 2026-12-13
- Supersedes: None
- Amends: [ADR-0042](0042-exclusive-staff-room-allocation-and-sleep.md)

## Context

ADR-0042 grants a spare room exclusively to one staff member for the run. A temporary departure does not release the room. This protects personal use but can keep a room reserved after its owner has slept and no longer needs it. Stage 2's roadmap identifies explicit release as follow-on work. The release must preserve the owner's agency and must not imply room sharing, transfer, or awareness by other people.

## Options considered

- Keep the exclusive grant for the whole run. This is simplest and protects future sleep access, but a room remains unavailable after its owner is rested.
- Release automatically after sleep completion, shift change, or departure. This returns rooms to stock without another choice, but silently removes a grant that may still matter to its owner.
- Let the owner explicitly release the grant at a natural decision point after leaving the room and falling below the existing sleep-fatigue threshold. This preserves the grant until the owner chooses and uses their own state as the reason to offer release.

## Decision

A staff member may choose to release only their own active, exclusive staff-room grant. Offer the choice at a natural decision boundary when the owner is awake, physically outside the allocated room, and fatigue is below the existing sleep-offer threshold. The choice does not start travel or move the owner.

Applying release atomically ends the current grant and records a source-linked `staff_room_released` event. The owner alone receives personal `room_released` outcome evidence. The owner's former room becomes eligible for a later reception offer only after it is otherwise unallocated and physically available under existing rules. Release does not notify or wake another person, create an offer automatically, or transfer the grant. A former owner who later again meets the current request criteria may use the existing reception flow to request accommodation.

This decision does not allow two people to share one room, shorten another person's occupancy, release an assigned guest room, or add handover, alarms, channels, or time-sharing. The active-grant row is deleted on release; its source-linked event and owner-only Evidence preserve the outcome.

## Consequences

- The owner retains control of the grant until making an explicit choice. A release ends personal use immediately and the owner may need a new reception request later.
- Room stock can become available again without exposing allocation state to other people's decision packets or forcing a decision wakeup.
- The release event preserves the reason and order in the run history after the active allocation is removed. No new allocation-history table is proposed.
- The fatigue threshold is an existing rule reused as an eligibility boundary, not a calibrated signal that the owner will never need the room again.
- The owner cannot release while physically in the room or asleep, which avoids removing personal-use permission under a current occupant.
- The typed choice changes the decision contract and requires owner-only evidence and replay coverage. Room sharing and consent by other holders remain separate decisions.
