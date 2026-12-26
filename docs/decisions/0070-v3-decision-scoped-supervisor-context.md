# ADR-0070: Scope supervisor identity to decisions that use it

- Status: Accepted, amended by [ADR-0078](0078-v3-manager-directed-demand-work.md)
- Date: 2026-12-23
- Supersedes: None
- Amends: [ADR-0068](0068-v3-voluntary-staff-meals.md)

## Context

`StaffProfile` is shared by personal, restaurant, work and task-offer decision packets. Requiring a direct supervisor on every non-manager profile made personal meal and ready-meal packet construction fail even though supervisor identity does not affect hunger, meal eligibility, dining choices or their mechanical outcomes. Reporting identity is materially relevant to supervisor task offers and their responses, where packet validation checks the named offeror against the direct supervisor. The current v3 cook and housekeeper packets expose generic demand-backed tasks, not supervisor offers; those choices do not use the reporting line either.

## Options considered

- Require a supervisor in every staff profile. This makes unrelated personal decisions carry organizational context and couples their validity to a field their behavior does not use.
- Remove supervisor identity from v3 decision packets. This would discard useful, already modeled reporting context from decisions that act on supervision.
- Allow supervisor identity to be absent from generic staff profiles and require it in decision contexts that rely on reporting relationships.

## Decision

Direct-supervisor identity is optional on the generic `StaffProfile`. When present, it must still satisfy the canonical reporting chain, self-reporting and hotel-manager constraints. Personal pressure, sleep, meal, restaurant wait, ready-meal and generic demand-backed work decisions do not require or include this identity. A decision that accepts or declines a supervisor-originated task offer includes the direct supervisor so its named offeror can be validated against the reporting line; task-offer validation continues to require that identity.

Omitting this provider-visible context changes packet semantics, so newly frozen packets use contract version 48. Historical version-46 and version-47 packets remain readable, including those that carry supervisor identity. This does not change the operator roster projection, canonical supervisor relationships or staff organization behavior.

## Consequences

- A staff member's personal meal decision can be formed from their own role, duty schedule and pressures without unrelated supervisor identity.
- New packet semantics are represented by centralized contract version 48; existing version-46 and version-47 packet semantics remain supported by the reader.
- Supervisor task offers keep an explicit typed reporting relationship and its existing validation.
- Packet consumers must treat absent `reports_to` as unavailable context and cannot infer a reporting relationship from the person's job alone.
