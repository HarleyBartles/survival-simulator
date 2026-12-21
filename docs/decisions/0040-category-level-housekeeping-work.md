# ADR-0040: Offer housekeeping work by category

- Status: Accepted
- Date: 2026-12-13
- Amended by: [ADR-0059](0059-housekeeping-active-cleaning-rollover-and-recovery.md)
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md)

## Context

Room cleaning is represented by one durable task per room. Offering each task separately makes the worker's and supervisor's provider-visible choice sets grow with the number of rooms. A category choice must preserve individual consent, known-location and access rules, atomic ownership, and the existing room-visit protocol.

## Options considered

- Keep one provider-visible choice per room. This preserves explicit room selection but scales packet size with hotel inventory and asks the provider to select a concrete target before the engine can revalidate it.
- Replace room tasks with one generic housekeeping task. This reduces choice count but loses the durable room-specific demand, expiry, access and causal lifecycle already used by the engine.
- Keep concrete room tasks as engine state, but let a worker choose the cleaning category and let a supervisor offer that category to a direct report. This requires a durable bounded offer and deterministic claim step while preserving task-level lifecycle records.

## Decision

Keep room-specific cleaning tasks as durable engine state. Present one bounded housekeeping category choice to an eligible housekeeper and one category offer per eligible direct report to the supervisor. Persist each supervisor offer with its frozen candidate task IDs and finite expiry, but do not reserve any task when the offer is created. The recipient must explicitly accept or decline.

At acceptance, the engine locks and revalidates the frozen candidates against current task status, ownership, worker eligibility, schedule, route, known location and physical access. It claims the first eligible task in stable target-location-code then task-code order within the same transaction as the decision outcome. If no candidate remains eligible, record and close the offer as unavailable without rolling back unrelated decisions. Do not include candidate task IDs or private occupancy in provider-visible offer text.

Retain the existing room visit, guest consent, silence, work-key, timed cleaning, interruption, causal event and replay rules from ADR-0010 and ADR-0023. Category decline and expiry apply a finite cooldown to both participants, bounded by the work review interval and candidate task horizon. This decision is scoped to housekeeping and does not generalize all staff work into category offers.

## Consequences

Provider choice counts no longer scale with room count for housekeeping. The engine, rather than the provider, selects and claims a concrete eligible room after acceptance. Durable category offers, candidate snapshots, cooldowns and causal resolution add persistence and migration complexity; acceptance, expiry, concurrency, privacy and replay therefore need focused service coverage.
