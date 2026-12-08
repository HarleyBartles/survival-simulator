# ADR-0011: Define place activities as scenario data

- Status: Accepted
- Date: 2026-12-08
- Supersedes: None
- Amends: ADR-0002; amended by [ADR-0012](0012-record-observed-co-presence-as-causal-events.md)

## Context

People need to choose where and how to meet needs such as hunger, thirst, fatigue and leisure. Hard-coded choices tied to specific places make it difficult to add hotel activities consistently and can offer actions without respecting what a person knows. A shared activity model also provides a foundation for later staff work.

## Options considered

- Add more role- and location-specific decision branches. This is quick for a small hotel, but duplicates requirements, effects, timing and failure behavior as places and roles grow.
- Let Jev invent activities and determine their physical effects. This is flexible, but bypasses engine-owned access, time, resource, replay and outcome rules.
- Store place offerings as scenario data and let the engine derive feasible typed choices from a person's known offerings and current situation. The engine executes requirements, costs, duration and effects, while Jev selects among those choices. This requires explicit offering and activity records but keeps behavior extensible and replayable.

## Decision

Describe activities at locations as scenario data. Each offering has a stable identity, place, activity and purpose, duration, access and equipment requirements, resource cost, need thresholds and mechanical effects. Each person has a sourced, time-stamped record of which offerings they know. The engine generates choices from that personal knowledge and feasible routes. For a remote choice, reaching the offering's location starts the selected activity after access and actual availability are rechecked; arrival alone grants no need effect. The engine advances activity time and applies effects. Jev receives the person's needs, known offerings, relevant personal history and typed feasible choices, and chooses among them. Jev does not invent offerings, determine availability, consume resources, or apply physical effects.

An offering already in progress or interrupted cannot be started again as a new offering. Starting an offering consumes pending urgent-need observations for the needs it addresses, while preserving any other needs in a multi-need observation. A meaningful unrelated event may still wake the person for other feasible responses; the engine suppresses another offering start until the current activity is continued, cancelled or completed.

An observed failure updates only the observing person's knowledge and attempt history. World inventory, power and access remain engine-owned facts and are not exposed in a choice before the person can know them. The first implementation includes hotel meals, drinks, rest, sleep and leisure; it does not introduce food preparation or staff work.

## Consequences

New activities can be added through scenario offering data and shared engine mechanics instead of separate decision scripts. Replays can explain why an option appeared, what the person knew, whether an encounter failed, and which effects occurred. Person-specific knowledge and dynamic availability add state that must be seeded, persisted and represented consistently in the Jev contract. The activity lifecycle becomes a shared seam for later staff tasks, so subsequent work must preserve requirements, duration, failure, interruption, progress and completion semantics.
