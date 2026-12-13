# ADR-0039: Coordinate party meals through explicit invitations

- Status: Accepted; table-fit rule amended by [ADR-0041](0041-party-table-joining.md)
- Date: 2026-12-12
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0034](0034-independent-meal-preparation-slots.md)

## Context

Guest `party_code` currently identifies people for room assignment; it does not express that they want to dine together. Group seating needs a durable, replayable way to establish consent without turning one person's choice into another person's meal choice. Table inventory and party coordination must also remain distinct from room occupancy, meal orders and kitchen capacity.

## Options considered

- Treat every member of a room party as an automatic dining group. This is simple but mistakes identity and accommodation for consent.
- Group any guests who arrive together. This cannot distinguish coincidence from a shared plan and is vulnerable to callback or row ordering.
- Let one guest choose the meal for their party. This suppresses individual eligibility and agency.
- Use explicit, time-bounded invitations with an individual accept or decline from each invited member. This records shared intent and consent, but adds durable interaction state, expiry and replay handling.

## Decision

Use explicit, opt-in invitations to coordinate one named meal window. An initiator's proposal expresses only their own wish to coordinate. Each invited member accepts or declines through that person's own eligible frozen decision boundary before the service window opens; an accepter may withdraw at a later eligible boundary before opening. No response expires at opening, when accepted membership freezes. Acceptance records intended company and timing only. Every person independently chooses whether to pursue an eligible meal, travels independently, and creates their own order only at the existing service-entry boundary.

Only present members of the accepted plan can form a shared dining cohort. Allocate a cohort atomically to one typed table that fits all its members, subject to the accepted two-top joining exception in [ADR-0041](0041-party-table-joining.md) when no single table fits. Never split a cohort or combine strangers. Party identity, room assignment, co-arrival and proximity do not imply consent. Invitation and response state is owner-scoped, source-linked, time-bounded and replayable; it does not expose invitees' private needs or activity to the initiator.

For deterministic co-arrival, the cohort window is the first 300 simulated seconds beginning at service opening. For a plan with no participant at opening, it begins at the earliest independently selected restaurant arrival. At the end of that window, freeze only accepted participants who independently selected the restaurant and arrived by the cutoff. This is a bounded coordination window, not a promise that an absent accepter will attend. The duration is a Stage 7a.3d policy candidate and must be reported in controlled arrival evidence; changing it later requires an explicit configuration or decision.

Model tables as explicit, fixed-per-run dining resources with stable identities and positive seat capacities. Derive restaurant seating capacity from the configured table inventory. Keep table occupancy separate from restaurant room occupancy, meal preparation capacity and each person's durable meal order. Do not resize inventory during a run.

## Consequences

- Consent, invitations, responses, accepted plans, individual meal choices, orders and table claims have distinct causal records and lifecycle state.
- The engine remains authoritative for invitation eligibility, time, expiry, table fit, allocation, access and service outcomes; Jev chooses only among the owner's eligible options.
- The database remains authoritative across boundary reconstruction, concurrency, restart and replay. Table claims and cohort orders must commit atomically and release at the defined shared-meal completion boundary.
- This decision does not calibrate table mix, total seating, arrival profiles, grace-tail duration or wait estimates. Stage 7a.3d must evaluate those choices against controlled arrivals and paired seeded hotel runs.
- This is limited to one current-window meal coordination. It does not introduce a general social-planning framework, stranger-sharing, non-eating companions, room service, food inventory or adaptive construction.
