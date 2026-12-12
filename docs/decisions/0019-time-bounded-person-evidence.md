# ADR-0019: Bound person-specific evidence by simulation knowledge time

- Status: Accepted
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0017](0017-structured-jev-state-and-grounded-option-criteria.md)
- Amended by: [ADR-0020](0020-person-specific-current-understanding.md)
- Amended by: [ADR-0027](0027-event-scoped-personal-evidence-identity.md)

## Context

The current `Evidence` record distinguishes `learned_at` from `effective_at`, but packet construction retrieves the latest records without a logical-time cutoff and calls them `known_facts`. A frozen decision must not expose a report or experience that the person learns later in the run. The packet should also distinguish a sourced record from a derived belief.

The database already links evidence to its owner and source event. W3C PROV-O provides useful provenance concepts for agents, events and derived entities, but a full RDF graph would add an unneeded representation and query layer. Temporal modeling distinguishes the time a claim concerns from the time it becomes known; these are simulation times in this application.

## Options considered

- Send the most recent evidence without an as-of filter. This is simple but can leak future knowledge into earlier decisions and historical views.
- Treat database insertion time as the sole knowledge clock. This is easy to query but mixes wall-clock persistence with deterministic simulation chronology and does not represent bootstrap history.
- Filter owner-scoped evidence by the decision's logical simulation time using `learned_at`, while preserving `effective_at`, source and source event. Keep frozen packets as immutable historical inputs. This prevents future knowledge leakage and keeps replay independent of database write timing.

## Decision

For a person-centred packet at simulation time `T`, include only that person's evidence with `learned_at <= T`, preserving its `effective_at`, evidence kind, source and event provenance. Use precise packet vocabulary (`known_evidence`) so raw records are not presented as a fully resolved current belief. Keep the packet's saved content as the historical record of what was supplied at that boundary.

`learned_at` and `effective_at` are both simulation-time values. The former describes when the person acquired the claim; the latter describes which world time the claim refers to. This is not a full database bitemporal model. Conflicting claims, explicit correction/supersession, stale validity and derived identity beliefs require later typed policies; arrival order alone must not resolve conflicting claims.

## Consequences

Historical decisions cannot gain later evidence when queried again, and Jev receives only knowledge available by that decision boundary. Packet schemas and consumers must use the clearer evidence terminology. The query remains bounded and owner-scoped. This choice does not define a general belief-revision system, probabilistic confidence, or a provenance framework package.
