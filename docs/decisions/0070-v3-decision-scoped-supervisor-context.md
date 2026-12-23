# ADR-0070: Scope supervisor identity to decisions that use it

- Status: Accepted
- Date: 2026-12-23
- Supersedes: None
- Amends: [ADR-0068](0068-v3-voluntary-staff-meals.md)

## Context

`StaffProfile` is shared by personal, restaurant, work and task-offer decision packets. Requiring a direct supervisor on every non-manager profile made personal meal and ready-meal packet construction fail even though supervisor identity does not affect hunger, meal eligibility, dining choices or their mechanical outcomes. Reporting identity is materially relevant to supervisor task offers and their responses, where packet validation checks the named offeror against the direct supervisor.

## Options considered

- Require a supervisor in every staff profile. This makes unrelated personal decisions carry organizational context and couples their validity to a field their behavior does not use.
- Remove supervisor identity from v3 decision packets. This would discard useful, already modeled reporting context from decisions that act on supervision.
- Allow supervisor identity to be absent from generic staff profiles and require it in decision contexts that rely on reporting relationships.

## Decision

Direct-supervisor identity is optional on the generic `StaffProfile`. When present, it must still satisfy the canonical reporting chain, self-reporting and hotel-manager constraints. Personal pressure, sleep, meal, restaurant wait and ready-meal decisions do not require or include this identity. Work and task-offer decisions retain the supervisor context where their behavior uses it; task-offer validation continues to require it for offer responses and verify the offeror.

Omitting this provider-visible context changes packet semantics, so newly frozen packets use contract version 47. Historical version-46 packets remain readable, including those that carry supervisor identity. This does not change the operator roster projection, canonical supervisor relationships or staff organization behavior.

## Consequences

- A staff member's personal meal decision can be formed from their own role, duty schedule and pressures without unrelated supervisor identity.
- New packet semantics are represented by centralized contract version 47; existing version-46 packet semantics remain supported by the reader.
- Supervisor task offers keep an explicit typed reporting relationship and its existing validation.
- Packet consumers must treat absent `reports_to` as unavailable context and cannot infer a reporting relationship from the person's job alone.
