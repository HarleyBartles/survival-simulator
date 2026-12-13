# ADR-0042: Allocate exclusive staff rooms through informed reception requests and allow off-duty sleep

- Status: Accepted
- Date: 2026-12-13
- Supersedes: None
- Amends: [ADR-0035](0035-personal-use-of-assigned-bedrooms.md), [ADR-0036](0036-seeded-live-guest-sleep.md)

## Context

ADR-0035 reserves personal bedroom use to the assigned guest party and leaves staff without a personal-room grant. ADR-0036 defines sustained, fatigue-grounded guest sleep and explicitly defers staff permission and a new wake channel. Stage 2 needs a bounded staff accommodation path that preserves those room and knowledge boundaries and makes staff rest possible without inventing an alarm or communication channel.

## Options considered

- Treat empty guest rooms as general staff amenities. This grants access from vacancy and exposes or relies on hidden allocation state.
- Add staff room allocation through an informed, voluntary reception request. A private, delivered offer can create a durable exclusive grant without revealing other occupants or moving the requester.
- Defer all staff sleep until shared-room consent and time-sharing are modeled. This avoids a first allocation policy but leaves exclusive spare rooms unusable for the bounded first slice.

## Decision

At run start, record the staff accommodation policy and deliver owner-scoped Evidence to staff as an explicit scenario setup fact. An off-duty staff member may choose to request accommodation only when fatigued to the typed sleep threshold, without a personal allocation, with that policy evidence, and with a feasible route to reception. Vacancy and other people's allocations are engine state and do not appear in the requester's packet.

Use the existing reception service lifecycle with a typed accommodation purpose. A receptionist may offer a currently unallocated spare guest room. The requester may accept or decline the delivered offer. Acceptance atomically grants the whole room exclusively to that person for the rest of the run; it does not move them or start sleep. Recheck current room availability at acceptance. The allocation is durable and unique by run/person and run/room. Leaving the room temporarily does not release it. Sharing, time-sharing, handover and explicit release require a later decision and are not inferred.

Only the allocated staff member may use their room's personal amenities. Staff sleep requires physical presence in their allocated room, off-duty status and fatigue at the existing threshold. Use the existing seeded 6-9 hour duration and fatigue recovery rate; suppress a duration that would reach or cross the next shift start. Preserve short rest separately, with its existing role/location rules and recovery effect. Ordinary needs accrue during sleep. Neither shift transitions, need thresholds nor unseen world changes wake sleepers. External interruption remains unsupported until an attributable stimulus reaches the person through a modeled delivery path.

## Consequences

- Spare-room knowledge, allocation, room permission, physical occupancy and sleeping capacity remain separate.
- Acceptance and service outcomes are causal and owner-scoped; it does not imply travel, sleep or another person's consent.
- Exclusive run-long allocation makes a bounded first slice possible but can strand a room after its holder no longer needs it. Release, sharing, late sleepers, consent conflicts and coverage consequences remain later Stage 2 work.
- The sleep mechanics reuse a seeded guest duration and recovery value without claiming those values are calibrated for staff.
- The absence of an external wake channel remains an explicit capability gap. This decision does not add manager/deputy coverage, named requests, phones, radios or automatic wakeups.
