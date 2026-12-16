# ADR-0048: Project bounded person state from source-linked history events

- Status: Accepted
- Date: 2026-12-16
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md), [ADR-0022](0022-record-engine-owned-activity-outcomes.md)

## Context

The simulation needs an as-of view of a person's historically supported location and activity. Current `Person` and `Activity` rows are mutable and cannot establish prior states. Existing run history and event records support intervention review, but they do not constitute a complete event-sourced world or guarantee deterministic reconstruction of every simulation field.

ADR-0003 defines recording committed run history for replay and intervention. ADR-0022 keeps relational Activity rows authoritative for current activity lifecycle state and records typed outcome events. A bounded person-state projection can complement both decisions only if its event contract states which intervals and transitions are supported, and returns unknown where that contract does not apply.

## Options considered

- Reconstruct prior state from current Person/Activity rows, planned routes, targets, schedules or decision packets. These sources are mutable or express intention rather than observed transition and can produce false history.
- Make Activities and all world state event-sourced. This would duplicate current-state authority and expand beyond the requested person location/activity view.
- Persist source-linked typed transition events atomically with state changes and project only covered person intervals. This adds explicit write and index costs while preserving the existing relational current-state model.

## Decision

Keep `Person` and `Activity` rows as the current mutable state authority. Persist normalized person identity, stable Activity identity where applicable, logical simulation time, per-run sequence, and typed transition facts in the same database transaction as the state change. A run declares a versioned history contract and effective coverage interval only when its required baselines and writers are covered by that contract.

The as-of person-state projection consumes only those typed events. It reports location as at-location, in-transit or unknown, and activity as none, a specific known activity or unknown. It fails closed for legacy, unversioned, uncovered, incomplete, or invalid event histories. It never infers actual location from a target, route, actor list, room assignment, schedule, option, candidate, or current mutable row. Activity and location are independent: activity can continue while location is in transit.

This is a bounded historical projection, not event sourcing, a complete deterministic replay engine, or proof that a producer did not silently omit an event while claiming coverage. Writer-path tests establish the supported producer contract; any interval lacking that contract remains unknown.

## Consequences

- State changes and their typed history facts must commit or roll back together, with stable identity and deterministic ordering.
- Every newly claimed transition needs producer-path coverage and a test that reaches the writer. Event-stream absence alone cannot establish that no transition occurred.
- Per-person history queries require a run/person/time/sequence access path; storage and write overhead are measured separately from query latency.
- Consumers must preserve unknown and incomplete states rather than fill gaps from current state or intended destinations.
- Existing replay/intervention and current Activity lifecycle decisions remain in force; the projection does not replace their state or event contracts.
