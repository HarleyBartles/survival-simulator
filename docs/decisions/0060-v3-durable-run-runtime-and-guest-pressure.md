# ADR-0060: Make the v3 Run runtime durable and pressure boundaries explicit

- Status: Accepted
- Date: 2026-12-22
- Supersedes: the v2 execution details of ADR-0053 for v3 Runs
- Amended by: [ADR-0081](0081-v3-guest-in-room-tv-recreation.md), [ADR-0083](0083-v3-guest-recreation-pressure-growth.md), [ADR-0084](0084-v3-voluntary-guest-reading.md), [ADR-0085](0085-v3-seeded-thirst-profile-and-meal-hydration.md), and [ADR-0086](0086-v3-guest-meal-opportunities.md)

## Context

The v3 hotel replaces the v2 execution path. Its SimPy environment is owned by one fenced Run worker and remains alive across ordinary committed decisions. SQL remains authoritative across worker loss. Guests also need individual hunger pressure whose time growth and decision opportunities survive pauses and reconstruction without duplicate application.

ADR-0053 describes rebuilding after ordinary decisions and relies on a narrower v2 state surface. Those rules conflict with the accepted v3 retained-runtime direction and cannot define v3 recovery.

## Decision

For v3 Runs, normal committed decisions update the current Run-owned environment and retain it. Reconstruct only after rollback, uncertain delivery, ownership loss, stale state, or process recovery.

MySQL recovery snapshots run under explicitly verified `READ COMMITTED` isolation while holding the Run row lock. Every v3 writer that changes the snapshot projection locks Run first. The snapshot captures the persisted simulation time, active domain timers, Run revision, decision-state version, and current owner fencing generation. Environment construction happens after the snapshot transaction commits. Before publishing the reconstructed runtime, the worker rechecks lease ownership and both versions. Boundary commits validate those same tokens and atomically persist SQL effects, clock, and command receipt.

Guest hunger growth is applied only as part of a committed simulation-time boundary. Each guest has persisted, deterministically seeded growth rate and tolerance. Exact integer remainder arithmetic makes partitioned time advances additive. Crossing a guest's tolerance schedules an optional D1 decision; it does not force a meal. Their D1 packet uses their persisted rate and tolerance in the pressure definition instead of exposing the shared v2 threshold and rate. Deferral persists a later review time and does not change the guest's activity. Consumption reduces hunger. Reconstructing from SQL does not reapply elapsed time already committed.

V3 D1 packets omit v2 meal-service schedules, meal windows, and party-meal terms. The standard restaurant is available throughout the simulated day and has no service-window eligibility rule.

## Consequences

The environment is a disposable projection, never a second source of truth. Snapshot correctness depends on the documented Run-first writer protocol and separate decision-state version updates for provider and decision rows. Recovery tests must use independent MySQL connections and exercise those writers. Future snapshot fields must be added to the same coherent versioned projection.

Restaurant and housekeeping transitions append person-scoped `WorldEvent` history in the same SQL transaction. These records preserve actor, location, choice or outcome facts and causal sequence links. A cook's accepted kitchen work links to the cook's D1 request. A guest's housekeeping access response links to the source access-request event, even when the source event is scoped to the housekeeper; a consented cleaning start links back to the response. Existing historical event storage and readers remain authoritative for old and v3 Runs.

When an occupant stops active housekeeping, the cleaner stays in the room while a timed exit is underway. The exit deadline is durable and included in runtime reconstruction. The room obligation is released only after the cleaner reaches the lobby; no guest can treat the stop request itself as proof that the room is clear.

The accepted v2 ADR remains historical for v2 Runs. The v3 runtime has no obligation to preserve the v2 runtime architecture or its execution compatibility.
