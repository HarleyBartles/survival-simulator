# ADR-0016: Generate a rules-driven hotel lead-up

- Status: Accepted
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0005](0005-seeded-family-identities-and-background.md) and [ADR-0006](0006-age-aware-child-agency-and-guardian-travel.md)

## Context

Independent random initial intentions and needs can describe inconsistent people. The hotel starts at 18:00 and needs plausible prior activity, knowledge and conditions while retaining seeded replay and person-specific information boundaries.

## Options considered

- Generate a static 18:00 snapshot and disconnected background: quick, but explanations and physical state may disagree.
- Run the full live decision process with Jev throughout the lead-up: rich choices, but adds provider calls and setup latency.
- Generate a baseline and advance a bounded rules-driven lead-up: provides causally connected initial state with simpler, faster setup, at the cost of an additional generation and handoff boundary.

## Decision

Generate a seeded baseline at Day 1 00:00 and advance rules-driven hotel activity to 18:00 without Jev calls. Persist the resulting state, random state and provenance-labelled history. Carry ongoing work and travel into the live run, whose elapsed clock begins at zero while its displayed clock begins at 18:00. The engine offers feasible grounded intention and activity choices; Jev chooses when live decisions are due. Existing personal-knowledge and replay boundaries apply. The scenario constrains everyone to be in the hotel at handoff. Version 17 runs an adult-only population and clears active minor ages and guardian/dependent mechanics; the child design remains in earlier versioned rules for separate future evaluation.

## Consequences

Needs and initial activities can be explained by recorded causes and the lead-up can skip empty intervals. The bootstrap rules and their handoff must remain consistent with live mechanics, person-specific knowledge, random state and elapsed-time semantics. Baseline facts and generated events must be distinguishable from live events. Implementation is planned separately and does not follow from this record alone.
