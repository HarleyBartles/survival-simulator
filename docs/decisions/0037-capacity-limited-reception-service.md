# ADR-0037: Model reception as a capacity-limited staffed service

- Status: Proposed
- Date: 2026-12-12
- Related: [ADR-0027](0027-event-scoped-personal-evidence-identity.md) for delivered reception Evidence; preserves its identity and ownership rules; [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md), [hotel accommodation, sleep and management coverage](../v2/hotel-accommodation-sleep-and-coverage.md)

## Context

The simulation has self-service information boards and a role-specific room-visit consent exchange, but it does not model a guest requesting help from a receptionist. The v2 roadmap's Stage 7b specified limited capacity, observed busyness, personal patience, wait/leave/return decisions, actual delivery or timeout, and personal history. The user authorized transferring that complete scope to accommodation Stage 2a after v2 Stage 7a.3c closes. Staff accommodation is a later Stage 2b consumer.

The first controlled query asks for the latest road report. Staff may hold a scenario-delivered, source-linked report; a guest may have only old or incomplete information. The engine must not give the receptionist global knowledge or grant every guest an answer because a world event exists. A report is evidence of what was reported at its effective time, not proof of current road truth. Existing `RoomVisitRequest` is consent-specific and must not become a generic request abstraction. Existing meal queues are a separate service domain.

## Decision

Use a reception-specific persisted inquiry need, service request and response lifecycle. A queue attempt references its unresolved inquiry; leaving or timing out closes only that attempt, while a delivered answer resolves the inquiry exactly once. A request records its owner, typed query, queue entry, stable order, status, causal events and relevant service task. One request at a time occupies the reception desk. A receptionist can serve it only while eligible and on shift; real demand is visible through the existing active-role-obligation path. The durable queue is FIFO by actual entry time and stable persisted sequence. Queue capacity is independent from service capacity.

At queue entry, the requester may receive only a modeled, privacy-safe observation of whether the desk appears busy and how many people are ahead. This is a snapshot of that person's experience, not global live queue knowledge. Queue changes do not wake unrelated people. A requester can wait until their bounded personal patience deadline or leave and pursue another eligible action. Leaving closes their current queue entry; returning later creates a new entry. A timeout, unavailable service, departure and completed delivery remain distinct causal outcomes.

At completion, the receptionist may deliver only the latest road report in their own Evidence, with its effective time and source. The wording is explicitly limited to the latest report they know, not current road truth. If they have no report, they deliver an explicit no-current-update result. The engine atomically closes the request, records completion and adds new owner-scoped Evidence for the requester, retaining source and effective-time provenance while setting learned time to delivery. A later world update does not mutate that belief. The service layer does not use an SLM to generate or repair answer content.

## Consequences

- Reception semantics remain independent from room-visit consent, meal service and self-service notice reading.
- Actual request delivery, personal knowledge and causal history can be inspected and replayed without omniscient state transfer.
- Staff schedules, breaks, competing pressure-backed activities and persisted role work affect capacity and waiting.
- Queue order, service duration and patience policy are explicit, replayable tuning inputs. Early mechanics runs do not calibrate population behavior.
- The first road-status query is a controlled use case. This decision does not add general hotel questions, reception briefing, language generation, source credibility learning, staff accommodation or sharing; these remain later slices.
- Same-time service completion, patience timeout, break closure and shift transitions require a documented stable phase order and exact-tie tests.

## Review conditions

Accept this ADR after the Stage 2a JIT and code agree on persisted lifecycle, single-slot capacity, FIFO order, owner-only observations and delivered Evidence; recovery/replay and exact-time tests pass; and an independent exact-head review finds no actionable privacy, eligibility or duplicate-delivery defect.
