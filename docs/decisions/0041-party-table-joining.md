# ADR-0041: Temporarily join restaurant two-tops for an accepted party

- Status: Accepted
- Date: 2026-12-13
- Supersedes: None
- Amends: [ADR-0039](0039-explicit-party-meal-invitations.md)

## Context

ADR-0039 currently allocates an accepted party-meal cohort to one typed table that fits all members. The user directed a bounded test of whether a party of three or four can temporarily occupy two free two-top tables pushed together, then release both so they are independent again, and clarified that adjacency need not be modeled. The current inventory has no floor geometry and the engine does not yet allocate shared party cohorts. The controlled sweep alone would not establish acceptance of this durable allocation boundary; this ADR records the accepted, bounded rule.

## Options considered

- Keep ADR-0039's single-fitting-table rule. This is simpler and avoids table joining, but a party of three cannot use two free two-tops when no four-top is available.
- Amend the table-fit rule to allow a committed party of three or four to atomically claim two free two-tops when no single table fits. This can use otherwise stranded small tables but adds multi-resource persistence, locking, replay and all-members release complexity.
- Permit arbitrary table combinations. This increases flexibility but expands the resource search and adds configurations without evidence.

## Decision

Amend ADR-0039's table-fit rule as follows. For an accepted, frozen dining cohort, choose the smallest single free table that fits. Only if no single table fits, a cohort of three or four may claim the two lowest-code free 2-tops as one joined capacity-four allocation. Treat any two free 2-tops as joinable; no adjacency or floor-geometry model is required. The engine makes this deterministic allocation; no staff role chooses or overrides the physical claims. Both physical claims commit and release atomically, remain unavailable to others until every cohort meal is served, and never admit strangers or partial cohorts. Cohorts larger than four cannot use this joining rule.

This accepts a bounded allocation behavior, not a restaurant inventory or calibration result. Stage 7a.3d still must test whether the behavior is exercised by actual eligible triple cohorts and compare waits, use, throughput and idle capacity across candidate table mixes. A four-person cohort is a constructed allocator/recovery fixture because the current seeded roster produces parties of at most three.

## Consequences

- A controlled sweep can compare capacity consequences but cannot claim engine validation or select the restaurant inventory.
- The implementation must add atomic group claims, deterministic member-to-table assignment, migration and reverse/rollback handling, plus restart/replay coverage before integrated dinner comparisons.
- No maitre d/front-of-house role is added. Consider a later staff role only if measured evidence motivates greetings, wait communication, reservations or exception handling; the engine retains authority over physical capacity and claims.
- This decision does not select table inventory, kitchen capacity, service-window grace or a calibrated hotel capacity.
