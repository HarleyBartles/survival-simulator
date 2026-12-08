# ADR-0002: Use Jev for person decisions within world rules

- Status: Accepted
- Date: 2026-12-06
- Supersedes: None
- Amended by: [ADR-0011](0011-location-offerings-as-data.md)

## Context

The simulation is intended to produce a run from world rules and individual decisions. Each person has a profile, experiences and limited knowledge. They can respond differently to the same pressure, while physical constraints must remain coherent.

## Options considered

- Use Jev for person decisions and explicit rules for the world: permits individual responses while keeping physical outcomes under simulation control.
- Drive people entirely through fixed rules: easier to reproduce, but leaves less room to explore Jev's role in individual behaviour.
- Let a model determine world state directly: flexible, but makes resource accounting, physical constraints and inspection harder to establish.

## Decision

Use the same Jev API routes as Sheg through an adapter. Give Jev the person's relevant profile, knowledge, history, situation and available choices. The engine validates the answer and resolves attempted actions using world rules. People perceive only information available to them and may hold or communicate mistaken beliefs. The frequency and scope of Jev decisions can evolve through iteration.

Decisions at the same simulated moment use a shared starting view. If required decisions fail after bounded retries or return invalid answers, pause the run for retry or stopping; do not silently substitute an action.

## Consequences

Decision contexts and options must be assembled from each person's perspective, not global truth. Provider latency, failure and non-determinism are part of run operation. The engine needs a decision boundary that retains successful answers and prevents partial application of a moment.
