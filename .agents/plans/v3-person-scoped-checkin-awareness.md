# V3 Person-Scoped Check-In Awareness Implementation Plan

> **For agentic workers:** Use this plan task-by-task and keep the behavior, recovery, privacy, review, and exact-head checks in the same capability slice.

**Goal:** Let a person who is physically present in the lobby witness another guest's check-in service beginning, then retain that public interaction as owner-scoped evidence in their later reception choice and personal event history.

**Architecture:** Reuse the accepted event-time co-presence pattern in ADR-0012. When check-in service starts, create one private observation event and one observed Evidence record for each other person in the same lobby; the service event remains the source and the observation is recorded in the same transaction. Expose the fact only to its owner through existing person detail, history, and a relevant frozen guest reception packet. Do not copy room assignment or other private check-in state into the observation.

**Tech Stack:** Django ORM, existing `WorldEvent` and `Evidence` models, typed `KnownEvidence`, v3 check-in transition, person history and frozen `DecisionPacket`.

**Execution Strategy:** `manual` - a single owner will coordinate one transaction-bound behavior across event production, evidence, choice and history, then obtain a fresh independent exact-diff review.

**Spec:** Accepted [ADR-0012](../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [ADR-0019](../../docs/decisions/0019-time-bounded-person-evidence.md), [ADR-0027](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [ADR-0048](../../docs/decisions/0048-bounded-person-state-history-projection.md), and [ADR-0071](../../docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md).

## Global Constraints

- Observation candidates are non-participants whose `location_id` matches the service-start event location at transition time and who are not in a durable travel state. Several v3 journeys retain the origin in `Person.location` until arrival, so those travelers are not lobby observers. The lobby is treated as one visible space because the current model has no line-of-sight or sub-location contract; never infer observation later from current location.
- The guest and receptionist who participate in the service are not observers of their own interaction.
- The witnessed fact may identify the guest, receptionist, public lobby location, service-start event and simulation time; it must not include `checkin_id`, assigned room, service duration/commitment, private needs, or another owner's knowledge.
- Persisted evidence and history belong only to each observer. The run-wide event feed must not expose observer-specific event rows.
- Reprocessing the same source event must not duplicate an owner's observation or history row, including when the original source had zero eligible observers.
- Owner Evidence points to the public `v3.guest.checkin_service_started` source event. Its event/owner/predicate identity prevents a retry from duplicating the fact. A separate private owner history event links causally to that source and is created only when the Evidence fact is first inserted. A private batch-completion event records that the observer set was processed, including an empty set, so later retries never infer witnesses from changed current locations.
- Passive observation does not wake a person, create an interaction, or itself alter a choice's eligibility.
- Do not change the externally visible event-history or decision packet contract version unless a concrete compatibility requirement is found.

## Review Focus

- A person arriving after service start must not receive the observation.
- A person whose stored location is the lobby but whose active journey is travelling must not receive the observation.
- The service participants must not receive an observer-only record, and a co-present third person must.
- Room assignment and private check-in details must remain absent from the observation, frozen packet and public event feed.
- Retrying observation of the same service event must preserve one Evidence record and one owner-history row.
- A later frozen reception packet must contain only the decision owner's as-of observation evidence.
- Malformed Evidence with the right predicate but the wrong subject kind or source-event identity must not enter a frozen packet.

## Acceptance Criteria

- Starting check-in service while another person is physically in the lobby persists exactly one observed fact for that observer and links it to the service-start event.
- A later reception choice for that observer carries the same source-linked fact, and the person's history contains the corresponding owner-only observation.
- A non-co-present person, either service participant, and an owner viewing another person's detail/history receive no such fact.
- Run-wide history omits private observer events and does not expose their payloads.
- Duplicate processing of one service-start event leaves the event and Evidence counts unchanged.
- Reprocessing after a person arrives at the lobby later does not retroactively add that person as a witness, including when the original source had no observers.
- An injected failure after the source service-start event and one owner observation write rolls back the entire transition, including service state, source event, and all observation records.
- Existing check-in timing, queue, service, room assignment, and knowledge delivery behavior stays intact.

## Plan

- [x] Add the failing transition-level tests first: a co-present third person is recorded, participants, active travelers and non-present people are not, and room assignment is excluded. Confirm that the missing owner Evidence makes the focused test fail, then restore the behavior with the implementation.
- [x] Add privacy, replay and recovery tests: owner history and later packet contain the observation, global and other-person reads exclude it, malformed or future Evidence is not visible, repeat processing cannot add a later arrival, and an injected failure rolls back the service-start event and observations.
- [x] Verify all supported service-start paths execute inside one transaction and wrap the transition atomically. Resolve event-time co-presence from location plus persisted travel state. Use the source event as the Evidence event and owner-scoped identity for idempotency, create a private person-history event causally linked to the source only when the owner fact is first inserted, and create a private batch-completion event even if the observer set is empty.
- [x] Add the observation predicate and private event-kind filter. Project only same-owner, as-of observations into the later guest reception choice using the existing typed evidence format.
- [x] Run the focused tests, the full `world.v3` and `world.history` suites with four workers, Django system checks and the no-migration check.
- [ ] Verify all required hosted PR checks on the exact final head.
- [x] Refresh the Stage 7 roadmap row and plan acceptance status. Review the final diff against ADR-0012, ADR-0019, ADR-0027, ADR-0048, ADR-0061 and ADR-0071; record why no ADR amendment or schema migration is needed.
- [ ] Obtain a fresh read-only independent review of the exact final diff, resolve findings, verify exact-head required checks, merge the PR, and fast-forward `main`.

## Recovery and Stop Conditions

- The source service event, private owner event and Evidence write must commit atomically. On failure, none of these observation writes may remain partially committed.
- A retry against a persisted source event must discover its batch-completion event and return without recalculating co-presence or appending owner history events, including when the original observer set was empty.
- Stop and refine scope if the actual lobby visibility contract does not support identifying both participants, or if the owner-scoped evidence cannot be represented without leaking private state.
- Do not expand this slice to routine arrival attention, family/relationship inference, generic social interactions, generated beliefs, or broader communication delivery.
