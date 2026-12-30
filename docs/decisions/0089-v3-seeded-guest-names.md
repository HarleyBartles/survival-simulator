# ADR-0089: Seed and persist guest names in v3 first-hotel Runs

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md) and [ADR-0071](0071-v3-scheduled-guest-arrival-and-check-in.md)

## Context

First-hotel v3 guest rows currently use `Guest N` display names. Full names make people legible in existing run, decision, and history views, but the Run seed already drives separate person-specific pressure profiles. Guest names must not consume or shift those draws. Scheduled arrivals must also have a stable name before the arrival boundary so worker recovery does not choose a new identity.

## Options considered

- Keep generic guest names. This keeps the display minimal but gives guests no distinct full name in the existing person surfaces.
- Use a shared global Faker seed or process-level random stream. This couples names to other generation calls and can make unrelated profile outputs sensitive to call order.
- Generate each full name from a dedicated purpose-scoped deterministic seed and persist it in the Run's existing person or scheduled-profile record. This isolates name generation, gives scheduled guests a stable name before arrival, and requires no new database field.

## Decision

First-hotel definition 18/ruleset v16 generates a deterministic English full name for each guest from the Run seed and stable guest code using a dedicated guest-name draw purpose and a local seeded Faker instance. Names are generated once when the Run is created. An in-house guest stores the value in the existing `Person.name` field; a scheduled guest stores it in the existing frozen arrival profile, and materialization copies that saved value. A deterministic candidate retry avoids duplicate full names within the Run without consuming pressure-profile draws.

Guest code remains the identity used by the engine, events, choices, routes, and foreign keys. A display name does not establish a party, family, shared room, or relationship. Guest gender remains `unspecified`; no identity is inferred from the generated name. Existing definitions 1-17 keep their current names and saved behavior. Existing API, UI, and decision projections continue to present the `Person.name` value for already materialized people; pending arrival profiles remain internal until materialization.

## Consequences

- Definition 18 Runs persist stable full names before scheduled arrivals and reproduce them after worker replacement.
- The name draw is separate from hunger, fatigue, thirst, recreation, and other seeded profiles; the existing profile values for a fixed seed and guest code remain unchanged.
- Names are readable display data rather than unique identity. The generator avoids duplicates within a Run, but separate Runs may contain the same name.
- The existing `Person.name` column and scheduled-arrival JSON profile carry the value; no migration or parallel identity system is needed.
- Faker is pinned in the project dependencies. Persisted Run state, rather than rerunning Faker during recovery, remains authoritative for names already generated.
- Definition 18 is an English first-hotel display convention, not evidence of a guest's real-world identity, nationality, gender, or relationship.
