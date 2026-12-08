# ADR-0004: Use direct Jev choices and evolve relationship importance from outcomes

- Status: Accepted
- Date: 2026-12-07
- Supersedes: None
- Amends: ADR-0002

## Context

The live worker currently sends a Jev Score pass over many individual context candidates before each Choice. Frozen boundary evaluation showed that these Score packets dominate request volume and payload size. Compacting history reduced estimated bytes, but did not establish that a relevance-scoring funnel is worth its cost or improves choices. The simulation also needs a way for person-to-person relationships to influence choices and evolve as people experience events.

The engine already records each person's perspective, relationships, event history, choices and deterministic outcomes. Jev's System One API supports typed questions over a shared state; multiple Choice, Score and Noul questions in one request are evaluated independently against that same state. Therefore a weight update that depends on the actual result of an action belongs after engine resolution, in a second phase.

## Options considered

- Keep Score-before-Choice relevance ranking: flexible context selection, but costly candidate fan-out and no demonstrated benefit over direct structured state.
- Hard-code a large event-kind-to-context/weight ruleset: inexpensive at runtime, but brittle and likely to grow with scenarios.
- Send direct compact person context, then ask Jev to assess relationship-weight changes from the person's recorded observed action/outcome delta: the engine retains factual and mechanical authority; Jev supplies subjective social interpretation.

## Decision

For new runs, use one direct Choice request per person with a deterministic compact person-specific state and the complete feasible option set. Keep every feasible option and the most recent 30 history entries exact; summarize older observed simulation events deterministically by event kind and outcome, with counts, time range and bounded participant/location examples. Preserve generated background and the full stored history in the simulation state. The packet must fit the configured provider byte limit before transport; never trim legal options to fit. Do not use Jev Score to select live context candidates. Keep the historical offline evaluation tooling and evidence isolated from production.

Store one directed relationship-importance scalar in `[0,1]`, separate from directional trust. Start at neutral `0.5`; send its definition and the owner's current values in later Choice context. After engine resolution, build owner-specific update packets from recorded observed events and the action/outcome evidence visible to that owner. For each incident relationship edge, Jev answers a Noul question about whether importance materially changed and a Score question for the new absolute value. Apply a Score only when the Noul probability is at least `0.7`; otherwise keep the prior value. Save accepted updates with the moment and replay them without provider calls.

Engine rules continue to decide feasibility, timing, movement, resources, infection and physical outcomes. A failed auxiliary weight update does not roll back a valid Choice or pause the run. Trust remains independent and retains existing rules. The first version models person-to-person edges only; care/reliance dimensions await the family model.

## Consequences

- Live decision fan-out drops from candidate Score packets plus Choice to direct Choice; an additional Jev request occurs only after a relational event is observed by a decision owner.
- Relationship meaning becomes an explicit cached part of each owner's state and can inform later choices without recalculating a graph on every decision.
- Scores remain subjective, are anchored to recorded evidence and are replayable because their accepted values are persisted.
- Jev-facing event history has a deterministic size bound while recent observations and every available choice remain intact; summaries describe patterns and are not exact event sequences.
- Initial `0.5` is neutral engine initialization, not a Jev judgment. A weight changes only when a later observed outcome passes Jev's explicit change gate.
- Stage 4b's compact-payload measurements remain useful historical evidence. The paired grouped full-run study is deferred and live batching stays disabled.
- At original acceptance, new runs used snapshot version 6; later stages have advanced the supported simulation version. Incompatible disposable runs can be cleared rather than migrated.
