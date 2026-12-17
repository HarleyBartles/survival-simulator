# ADR-0043: Persist per-run schedules and observation windows

- Status: Accepted, amended by [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md)
- Date: 2026-12-13
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md)

## Context

The calm-hotel simulation needs bounded experiments that move a meal service or staff break without changing the normal schedule for other runs. Dinner currently opens at the 18:00 bootstrap handoff, too late for a guest to propose and invite companions to that same dinner. The engine also needs to observe a useful interval without requiring a full day, while keeping simulation time and exact-boundary events coherent.

Run inputs affect reproducibility and must remain inspectable after the code's default schedule changes. Bootstrap history and live simulation share one 18:00 handoff. A time cap can coincide with a completion, pressure threshold or scheduled transition, so its endpoint semantics must be explicit and recoverable.

## Options considered

- Change global catalog and staff rota times. This makes one experiment alter every run and makes old configurations depend on current code.
- Move bootstrap handoff or split its SimPy processes. This expands the slice into travel and handoff persistence without being necessary to create a same-day dinner lead-in.
- Keep fixed schedules and require 24-hour runs. This prevents focused observation and does not support comparing run-specific service windows.
- Persist a typed, resolved schedule per run and an optional exclusive observation end. This preserves the default behavior while allowing bounded, reproducible treatments and explicit continuation.

## Decision

Persist every run's fully resolved meal windows and staff-break intervals. New runs that omit overrides receive the current normal schedule. Only meal windows and post-handoff staff breaks are configurable in this interface; other event schedules remain outside its scope. Validate IDs, time ranges, declared ordering, fixed durations, shift membership, cook coverage and meal/break overlap before creating a run. Do not mutate catalog defaults or existing runs when an experiment uses an override.

Keep the bootstrap/live handoff at 18:00. Derive bootstrap meal history only from configured windows that close strictly before 18:00. Windows that straddle or close at the exclusive handoff are invalid; windows opening at or after 18:00 belong to the live engine. Pre-handoff staff breaks remain canonical.

An optional absolute simulation-time end bounds an observation interval exclusively. The engine integrates state to the end, records the interval, pauses the run and leaves events due exactly at the endpoint unprocessed. Continuing an ended interval requires an explicit later end or explicit unbounded continuation. The next advance processes each deferred exact-end event once at its original logical time. Manual pause/resume for an unbounded run keeps its existing behavior. Wall-clock latency never advances simulation time.

The Stage 1 dinner treatment may set dinner to 20:00-22:00, move the two overnight cooks' breaks to 22:00-23:00 and 23:00-24:00, and end observation at 23:00. This is a per-run experiment, not a change to the normal hotel schedule or a restaurant inventory recommendation.

## Consequences

- Run records now carry the schedule needed to interpret meal eligibility, staffing, packets, outcomes and replay independently of later defaults.
- Focused studies can observe a lead-in, service window and post-close tail, then continue deliberately when required.
- The first implementation is intentionally narrow. Arbitrary event scheduling, pre-handoff staff-break overrides, handoff changes and duration changes require separate decisions.
- Every exact-end deferred event must be preserved in the run state and consumed once on explicit continuation.
- Existing runs must be migrated to their existing normal schedule without being rescheduled.
