# ADR-0042: Allocate exclusive staff rooms through informed reception requests and allow off-duty sleep

- Status: Accepted; amended by [ADR-0045](0045-consent-based-staff-room-coallocation.md) and the 02k sleep-duration implementation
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

Use the existing reception service lifecycle with a typed accommodation purpose. A receptionist may offer a currently unallocated spare guest room. The requester may accept or decline the delivered offer. Acceptance atomically grants the whole room exclusively to that person for the rest of the run; it does not move them or start sleep. Recheck current room availability at acceptance. The allocation is durable and unique by run/person and run/room. Leaving the room temporarily does not release it. Sharing, time-sharing and handover require separate decisions and are not inferred. Voluntary owner release is governed by the amending ADR-0044.

Only the allocated staff member may use their room's personal amenities. Staff sleep requires physical presence in their allocated room, off-duty status and fatigue at the existing threshold. Offer voluntary 6, 7, 8 and 9 hour sleep durations within the existing catalogued range. For each option, show the next shift start and end, scheduled break, projected sleep end, and scheduled-work overlap excluding the break. Do not suppress a duration because it reaches or crosses shift start, and persist the exact selected duration from the frozen option. Preserve short rest separately, with its existing role/location rules and recovery effect. Ordinary needs accrue during sleep. Neither shift transitions, need thresholds nor unseen world changes wake sleepers; the selected sleep runs to its natural end. The direct named-supervisor-offer path is the sole modeled external wake stimulus: when an eligible offer is successfully created for a sleeping staff member in their allocated room, the same run-locked transaction records one `activity_interrupted` event linked to that exact offer, then freezes a fresh decision only for the recipient. The recipient explicitly chooses accept or decline; wake does not claim work. Shift clocks, alarms, passive notices, generic events and unrelated offers do not wake sleepers. This slice creates no bystander observation, Evidence, knowledge or belief.
A delivered room offer has a finite response window frozen on the offer. New runs use a typed per-run setting of 900 simulated seconds as an initial, uncalibrated default; `expires_at` is persisted as `offered_at + setting`. The owner may accept only before the deadline. At the deadline, an unanswered offer becomes `EXPIRED`, leaves `responded_at` null, and records one source-linked `no_response` outcome for the owner. This is passive: it does not wake or interrupt the owner, allocate or release a room, or automatically repeat the request. The owner can experience the outcome at a later natural decision.

Observation ends are exclusive. An offer expiring exactly at the observation cap remains pending without an expiry event; the first explicit continuation processes its original deadline once before freezing decisions. Existing pending offers are backfilled with a full window from `max(run.simulation_time, offered_at)`. Existing terminal offers retain status and response time and receive a synthetic deadline strictly after that historical response; the migration does not imply the new policy applied in the past, emit events, change allocation, or advance simulation time. Queue timeout, explicit decline, unavailable room, no response and an inaccessible route remain distinct.

## Consequences

- Spare-room knowledge, allocation, room permission, physical occupancy and sleeping capacity remain separate.
- A delivered offer expiring without a choice is recorded as owner-only no-response, not refusal; the uncalibrated 900-second initial window is frozen per run and per offer.
- Acceptance and service outcomes are causal and owner-scoped; it does not imply travel, sleep or another person's consent.
- Exclusive allocation preserves a holder's room until they choose to release it under ADR-0044. Staff may choose to sleep through a shift boundary; the selected duration controls natural completion and the clock does not wake them. The 02l slice adds a direct named-supervisor-offer wake for its sleeping recipient, followed by a fresh voluntary choice; calibrated coverage consequences remain later Stage 2 work.
- The voluntary 6-9 hour choices and recovery value reuse existing catalogued values without claiming staff sleep preferences or recovery are calibrated.
- No general external wake channel is implied: only an existing direct supervisor offer can wake its named sleeping recipient. This decision does not add alarms, phones, radios, passive-notice wakeups, automatic acceptance or bystander knowledge.
