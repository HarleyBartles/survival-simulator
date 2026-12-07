# ADR-0008: Offer purposeful leisure after downtime

- Status: Accepted
- Date: 2026-12-07
- Supersedes: None
- Amends: ADR-0003

## Context

The simulation can complete a useful intention and schedule a short generic downtime activity, but once it ends a person has no ordinary leisure activity to choose. In addition, a confirmed road report is delivered without completing the road-information goal, so the person can continue treating the same question as unresolved.

## Options considered

- Let the person immediately choose another survival intention. This advances the loop but makes a shelter-in-place hotel population behave as if everyone is continuously task-driven.
- Add a full daily schedule, job and amenity model now. This provides more structure but depends on staff shifts and routines that are later roadmap work.
- Add bounded, location-backed leisure actions after downtime and close a road-information intention only on a concrete sourced report. This creates purposeful low-pressure activity while leaving schedules and work duties for later.

## Decision

After a concrete road-open or road-blocked report from a named source, mark a guest's active road-information intention complete and record the source and report. A no-update response does not complete the goal. The existing engine starts bounded downtime after intention completion. When downtime expires, the engine offers supported leisure actions where available: reading where books are modeled, and watching television where a television and power are available. If the person is elsewhere, the engine may offer a route to a known leisure location; the person chooses whether to travel before choosing an activity. A minor cannot start a solo leisure trip. If a guardian has dependent children present, the existing family-travel proposal and response flow governs the trip. Arrival is a new decision point for choosing leisure; it does not implicitly start a rest activity. Jev chooses the activity; the engine records its start/end and advances time mechanically without additional Jev calls. Known-route travel and active timed activities also advance without repeat decisions unless a new observation interrupts them.

## Consequences

- Repeated road questions stop for the person who received a confirmed report, while other people still act on their own information.
- The simulation gains an observable non-emergency activity without introducing full personal schedules or staff duty assignments.
- Reading material and television availability are explicit location amenities; a television option disappears when power is unavailable.
- Recreation remains an activity, not an intention that can silently repeat or run outside its duration. After it ends, the person returns to ordinary intention selection.
