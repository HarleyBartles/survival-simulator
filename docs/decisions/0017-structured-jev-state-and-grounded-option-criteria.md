# ADR-0017: Send structured state and grounded option criteria to Jev

- Status: Accepted
- Date: 2026-12-10
- Supersedes: None
- Amends: [ADR-0002](0002-use-jev-for-person-decisions.md)

## Context

Jev choices depend on the supplied person state and the available options. The v2 adapter serialized the frozen `DecisionPacket` into a JSON text string, removed its options from that state, and sent each option as only its display label in the choice criteria. The packet already records the engine's eligibility reason, but Jev could not see it. This made the provider boundary less informative than the frozen decision record and obscured why each option was available.

The direct TypeSafe System One API and OpenRouter Decisions API both accept state as a JSON object. TypeSafe's own guidance also distinguishes code-owned factual rules from Jev's semantic judgment. The engine should establish feasibility; Jev should judge which feasible option fits this person.

## Options considered

- Keep the JSON-encoded state string and labels-only criteria. This is compact but hides structure from the provider and drops the option's existing rationale.
- Put the full option list into state and send labels as criteria. This duplicates the list and makes the actual answer alternatives harder to audit.
- Send the frozen packet fields as structured state, with each stable option ID mapped to a concise criterion containing its label, eligibility reason, setting and estimated simulated duration. This preserves the typed boundary and makes each candidate intelligible while leaving feasibility in code.

## Decision

Send the frozen packet as a JSON object in `state`, excluding `options`. Send each option separately through the Jev choice `criteria` map, keyed by its stable option ID. The criterion text includes the display label, the engine-recorded reason it was eligible, its setting meaning when known, and estimated simulated duration. Do not add internal target IDs to the prose.

The engine remains responsible for option eligibility, physical feasibility, access, timing and outcomes. Jev chooses among the offered options from the person's supplied profile, pressure values, known facts and current situation. Criterion descriptions explain the candidates; they do not replace engine rules or grant hidden knowledge.

Keep one authoritative normalized pressure mapping on `PersonState`; do not duplicate it as a top-level `DecisionPacket.pressures` field. Include the canonical codex terms in the packet so Jev receives the meaning and endpoints of each supplied scale and the unit and epoch of logical time. A normalized urgency scalar ranges from 0 (no current pressure) to 1 (highest defined urgency), with intermediate values representing model intensity, not probability. Simulation time is integer seconds from Day 1 00:00 and never wall time. Keep the contract identity stable and store its changing numeric version only in the centralized `CONTRACT_VERSION` constant. Old packet compatibility is not required; disposable local runs may be cleared when changing the contract.

## Consequences

Provider requests now preserve structured fields and explain the candidates, improving interpretability and keeping the provider input aligned with the saved packet. The codex terms travel with the packet so values such as pressure scalars and simulation time have explicit meaning at the decision boundary. The added descriptions increase input size modestly, so the existing request-size guard and usage evidence remain important. Engine eligibility remains testable without a paid provider call. This decision does not settle the full codex schema, person-specific belief resolution, knowledge staleness, or future activity offering model.

## References

- [TypeSafe System One API reference](https://api.typesafe.ai/redoc)
- [OpenRouter's official Jev integration guide](https://openrouter.ai/blog/tutorials/how-to-use-jev/)
- [TypeSafe: Don't Call It a Decision Model](https://typesafe.ai/blog/dont-call-it-a-decision-model)
