# Simulation design principles

Use these principles to resolve open design questions and review proposed behavior. They are a concise decision rubric, not a replacement for the [simulation invariants](../docs/v2/simulation-invariants.md), accepted [architecture decisions](../docs/decisions/README.md), current roadmap, or user direction.

This is living guidance. When an accepted user decision, ADR, invariant, roadmap direction, or implementation evidence materially changes a principle, update or retire the stale guidance as part of the same reviewed planning/decision slice. Keep detailed contracts in their canonical ADR or invariant; if the principle remains sound, leave this file unchanged.

When a question remains open, first look for a current user decision, a relevant invariant or accepted ADR, and an existing code path with the same meaning. Precedent is useful evidence for consistency and reuse; it is not binding when it conflicts with a newer decision or the simulation's governing constraints. Record unresolved product choices instead of silently turning an analogy into policy.

## Principles

1. **Build one coherent simulation.** A new behavior should compose with the application's existing needs, intentions, decisions, actions, locations, services, activities, events, personal knowledge, time and replay. Explain how it connects to those systems and what reusable interface it adds. Prefer shared typed primitives over a separate scripted flow for each need, object, role or location. Use a distinct path only when the represented real-world semantics genuinely differ.
2. **Represent a real situation.** Say what would happen in a hotel with people in it: who is present, what the situation is, what changes, and what constraints apply. Choose an honest abstraction of that process. Do not add machinery that represents no decision-relevant real-world fact.
3. **Give agency and mechanics their proper roles.** The engine establishes state, feasibility, access, timing, resources and outcomes. In the current design, local d1/System One handles person choices with hosted Jev fallback ([ADR-0026](../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md)); Qwen handles language. D1 may serve other explicitly modeled stochastic work. Model outputs must not bypass engine rules or typed options. Seeded randomness may represent explicit variation, but should not disguise a missing person, cause or decision.
4. **Respect each person's point of view.** Keep world state separate from what a person has experienced or learned. Ground their options in information available to them. Treat exposure, attention, observation, knowledge, belief and decision as distinct; preserve unknown when evidence is insufficient.
5. **Keep causes and time traceable.** A surprising choice or outcome should be explainable through its trigger, person's situation, eligible options, selected action, mechanical result and relevant follow-on events. Preserve stable event order and enough recorded input for deterministic replay. Do not claim more historical coverage or certainty than the recorded evidence supports.
6. **Start simple and grow from evidence.** Prefer the smallest design that preserves the needed behavior and leaves a clear extension seam. Add complexity when a concrete case requires it, not just because it might be useful later. Simplicity does not excuse breaking a core invariant or omitting a necessary causal link.
7. **Use matching precedent, not cargo-culted shape.** Search for an existing feature with the same semantics and inspect its code, tests, ADR and observed behavior. Reuse its contract when it fits; do not copy a workflow just because its file or class looks similar. Tests should protect observable behavior and fail for the reason they exist, not freeze incidental implementation shape.
8. **Treat interesting mutants as candidates, not automatic defects.** Unexpected emergent behavior can make a simulation unpredictable and interesting. Trace what produced it and ask whether it is a plausible outcome of this hotel and its people, consistent with accepted invariants and causally supported. Preserve coherent variation that fits the simulation; correct outcomes that lack a real cause or violate the model's rules. Validate the causal path and meaningful negative cases. Use representative runs and multiple seeds for population claims; measure performance before proposing optimization. Label results as measured, constructed or extrapolated and state their limits.

## Quick design check

- What real situation are we representing, and how does this behavior fit with the other application systems?
- Which existing precedent has the same semantics? Does it fit the current invariants and user decisions?
- Which parts are engine mechanics, a person's decision, language expression or explicit seeded variation?
- What can each affected person know, and what event supports that knowledge?
- Can we trace and replay the cause and outcome? What behavior would prove the design works, including when its premise is absent?
- Is this unexpected behavior an interesting, causally supported mutant that fits the simulation, or does it expose a real defect?
- Is this the simplest coherent version, and what evidence would justify adding more complexity?
