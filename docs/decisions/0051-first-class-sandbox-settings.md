# ADR-0051: Treat Sandbox settings as first-class Run inputs

- Status: Accepted
- Date: 2026-12-17
- Supersedes: None
- Amends: ADR-0003 (record runs for replay and intervention) and ADR-0043 (persist per-run schedules and observation windows)

## Context

The simulation already has run-specific values such as meal timing, service capacity, duration and room counts. Those values have accumulated as separate parameters, while future work will need additional controls for housekeeping and other service behavior. Comparisons are only useful when the exact settings used by a run can be inspected and replayed. Defaults also need to represent a balanced starting simulation rather than arbitrary code constants.

## Options considered

- Keep each new value as an unrelated run-creation parameter. This preserves local simplicity but makes the user-facing run configuration hard to discover and reason about.
- Put arbitrary unvalidated values into a general-purpose settings bag. This makes additions easy but weakens meaning, validation and reproducibility.
- Present named Sandbox settings as a first-class part of run setup, with a default for each setting and a persisted effective value for each run. This keeps configuration discoverable and lets individual features add controls as needed.

## Decision

Call the first-class run-configuration group **Sandbox settings**. Each setting has a named meaning and its own sensible default. A user may override settings during run setup, before the run starts. At run creation, persist the effective values, including defaults for settings without overrides. Once the run starts, its effective settings are immutable.

Defaults are working values to discover and improve through simulation evidence. Changing a default affects future runs only; it never changes a run already created. Add settings as features need meaningful controls, and define each setting's unit, valid values, and default rationale with that feature. This ADR establishes the run-configuration lifecycle and grouping; the implementation JIT decides the exact schema, validation and setup UI.

## Consequences

- Run inputs remain inspectable and reproducible after defaults evolve.
- Capacity studies can compare explicit settings and role rosters without silently changing prior runs.
- Defaults require evidence and review; a setting is not calibrated merely because it has a value.
- Each feature owns its setting semantics and must avoid introducing an unused generic parameter surface.
