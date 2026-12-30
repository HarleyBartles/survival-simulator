# ADR-0089: Seed first-hotel gender and guest names in v3 Runs

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md) and [ADR-0071](0071-v3-scheduled-guest-arrival-and-check-in.md); amended by [ADR-0090](0090-v3-seeded-staff-names.md)

## Context

First-hotel v3 guest rows currently use `Guest N` display names, and guest and staff gender is `unspecified`. Full names make guests legible in existing run, decision, and history views. Individual seeded gender and names must not consume or shift person-specific pressure profiles. Scheduled arrivals must have stable gender and a name before the arrival boundary so worker recovery cannot produce a different profile.

## Options considered

- Keep generic guest names and unspecified gender. This preserves the current display but gives guests no distinct full name or seeded gender in existing person surfaces.
- Use a shared global Faker seed or process-level random stream. This couples demographic draws to other generation calls and can make unrelated profile outputs sensitive to call order.
- Draw each person's gender and each guest's name from separate purpose-scoped deterministic seeds and persist values in the Run's existing person or scheduled-profile record. This isolates the draws, gives scheduled guests a stable profile before arrival, and requires no new database field.

## Decision

First-hotel definition 18/ruleset v16 draws a deterministic female or male gender for every guest and staff member from the Run seed and stable person code, with an independent 50/50 probability per person. This is not an exact population split. The gender draw uses its own purpose and does not affect role, eligibility, or behavior. Each guest's deterministic English full name is then generated from the matching Faker gender provider using a separate name-specific purpose and local seeded instance. Gender and names are generated once when the Run is created. An in-house guest stores gender and name in the existing `Person` fields; a scheduled guest stores them in the existing frozen arrival profile, and materialization copies those saved values. A deterministic candidate retry avoids duplicate full names within the Run without consuming pressure-profile draws. Staff retain their role-based display names while their gender is persisted from the seeded draw.

Guest code remains the identity used by the engine, events, choices, routes, and foreign keys. A display name does not establish a party, family, shared room, or relationship. Names are generated from an explicit gender draw; gender is never inferred from names. Existing definitions 1-17 keep their current names, unspecified gender, and saved behavior. Existing explicitly supplied profiles may continue to use `unspecified` or `nonbinary`; gender does not grant or remove any role, choice, access, or eligibility. Existing API, UI, and decision projections continue to present the saved gender and `Person.name` value for already materialized people; pending arrival profiles remain internal until materialization.

## Consequences

- Definition 18 Runs persist stable gender and guest names before scheduled arrivals and reproduce them after worker replacement.
- The gender and name draws are separate from hunger, fatigue, thirst, recreation, and other seeded profiles; existing profile values for a fixed seed and person code remain unchanged.
- Names are readable display data rather than unique identity. The generator avoids duplicates within a Run, but separate Runs may contain the same name.
- The existing `Person.name` column and scheduled-arrival JSON profile carry the value; no migration or parallel identity system is needed.
- Faker is pinned in the project dependencies. Persisted Run state, rather than rerunning Faker during recovery, remains authoritative for names already generated.
- Definition 18 uses an English first-hotel display convention. Generated gender and names are scenario profile values, not evidence of real-world identity, nationality, or relationships.
