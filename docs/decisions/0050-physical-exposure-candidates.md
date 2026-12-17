# ADR-0050: Persist generic physical exposure candidates separately from observations

- Status: Accepted
- Date: 2026-12-16
- Supersedes: None
- Amends: None

## Context

The simulation has a board-specific `NoticeExposureCandidate` and owner-scoped Evidence, but future consumers may need a generic record that a person could have been physically exposed to an event. A possible encounter does not prove that a person attended to, observed, read, understood, believed, or acted on it. Current hotel topology has locations and connections, including persisted entrance lock state and source-linked secured/reopened events. It still has no within-location positions, geometry-derived line of sight, or sound propagation.

The engine updates a person's location during a SimPy arrival callback and persists `person_arrived` with a stable per-run sequence. The final mutable `Person.location` cannot reconstruct who else was present at that callback, especially for tied arrivals and people whose location remains at the last stop while they travel.

## Options considered

- Derive possible exposure from the final person/location rows after the advance. This is simpler but can include future same-time arrivals and travelers who have already departed.
- Widen the notice-specific `NoticeExposureCandidate` table. That would mix a board/post rule with generic physical possibilities and weaken its owner-scoped notice contract.
- Capture co-presence at the actual arrival callback, carry it separately from public event payload, and persist generic rows linked to the exact source event. This preserves order and costs additional internal result data, rows, indexes, and coverage state.

## Decision

Keep `NoticeExposureCandidate` notice-specific. Persist generic `PhysicalExposureCandidate` rows for `person_arrived` and for the exact `activity_failed` event generated when a route attempts either the locked `corridor-f0`/`restaurant` entrance or the canonical locked `lobby`/`reception` connection. PR #276 adds the reception crossing trigger while retaining the same candidate contract. At each arrival or locked-failure callback, capture other people whose current location equals the trigger location, excluding the actor and anyone with a running or resource-waiting activity on an unfinished travel route. Preserve callback ordering for equal simulation times. Map the private event ordinal to the exact `WorldEvent.sequence` in the same run-locked transaction; do not match by non-unique person/activity/location/time tuples. A locked-failure candidate says only that another person was recorded at the approach location at failure time; it does not identify a cue or prove sensory access. The Stage 3 notice consumer remains limited to its separately specified arrival trigger.

The generic row identifies the run, exact source event, recipient, location, and simulation time. A uniqueness constraint on `(run, source_event, recipient)` makes replay idempotent. Validate same-run identities and consistency with the source event before writing. Persist candidate rows, source events, changed state, and candidate coverage atomically.

Carry event-time recipient codes only as private engine-result metadata. It is never copied into `WorldEvent.payload`, actors, public API/history serialization, decision packets, or provider requests. A provider-work result may retain it internally until normal run cleanup so an exact cached result can be applied without recomputing recipients. A pre-feature cached result without the metadata creates no candidates and breaks any claimed continuous candidate-coverage interval; current person rows cannot fill that gap.

Run coverage is candidate-specific and versioned independently from person-state history. Version 1 records arrival-only candidate coverage. Version 2 records complete event-time metadata for arrivals and qualifying locked-entrance failures, with an exclusive lower `(simulation time, last prior event sequence)` cursor and inclusive upper `(applied boundary time, last event sequence committed by that boundary)` cursor. An explicit private result marker distinguishes v2 results from unmarked cached v1 results. Unmarked v1 results remain arrival-only; they do not extend or certify a v2 interval. Legacy events are not backfilled. A run with null candidate coverage has no certified candidate interval.

These rows state physical co-presence possibility only. They do not claim geometry-derived visibility or audibility, attention, observation, reading, Evidence, knowledge, belief, decision influence, or wakeup. A later consumer applies its own location, board, audience, source-order and cognition rules. The current Stage3 notice interface remains arrival-only: a consumer may join `source_event` to a qualifying same-run typed board post only when the post precedes the arrival trigger and its reception/public-to-guests or staffroom/staff-only policy matches. A blocked-crossing candidate does not widen that consumer; restaurant entrance passage remains a separate direct typed trigger. This ADR adds no consumer behavior.

## Consequences

- Candidate writers must be exercised through producer-path tests, including actual SimPy callback order, in-flight exclusion, exact source sequence, cached-result replay, privacy, legacy gaps, and transaction rollback.
- Candidate-specific coverage cannot be inferred from generic history coverage, migration state, existing events, intended routes, or current mutable rows.
- Internal recipient metadata is durable within exact provider-work cache records until normal cleanup; API and provider boundaries must keep it private.
- Candidate storage and write overhead are separate from actual observation or personal-knowledge costs. No candidate read endpoint or natural-use/performance claim follows from this decision.
- The Stage3 join is a limited interface only. It must not convert candidate exposure into notice reading, interpretation, belief, or a wakeup.
