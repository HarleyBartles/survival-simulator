# ADR-0090: Seed first-hotel staff display names in v3 Runs

- Status: Accepted
- Date: 2026-12-30
- Supersedes: None
- Amends: [ADR-0054](0054-curated-versioned-scenario-definitions.md) and [ADR-0089](0089-v3-seeded-guest-names.md)

## Context

ADR-0089 introduced seeded gender for guests and staff and seeded full names for guests. Staff still use job-title strings as their `Person.name`, even though staff projections separately carry a typed job title and department. The user directs seeded staff names while preserving those titles, stable codes, existing seeded profiles, and behavior. Definition 18 and earlier are already persisted recipe identities and must keep their existing names.

## Options considered

- Keep job-title strings as staff names. This preserves the current projection but provides no individual staff display names.
- Generate staff names through a shared global Faker or random stream. This can couple names to roster order or change existing seeded profiles.
- Reuse the purpose-scoped seeded person-name seam with each staff member's already-persisted seeded gender and stable code. Save the resulting display name in the existing `Person.name` field and preserve typed job metadata as a separate projection.

## Decision

First-hotel definition 19/ruleset v17 generates a deterministic English full name for each staff member from the Run seed, stable staff code, existing seeded gender, and a staff-name purpose that is separate from guest-name and profile draws. Names are written once to the existing `Person.name` field during Run creation and are not regenerated during worker recovery. Definition 18 and earlier retain their current role-based staff names. Definition 19 keeps the definition-18 guest-name output, gender, and all other seeded person-profile values unchanged.

The shared name generator accepts explicit person-code/gender inputs; it does not infer gender from a name, change gender, or use job title as identity. Staff codes remain the engine, event, choice, route, and foreign-key identities. Existing typed job definitions remain the source for staff title and department, shown separately from the person's display name in API, UI, and decision projections. Names do not establish a family, party, shared room, or relationship and need not be globally unique across Runs.

No database migration or parallel identity field is required. Persisted `Person.name` is authoritative for Run reads and recovery. Historical definitions and explicitly supplied profiles keep their prior values.

## Consequences

- New first-hotel Runs pin definition 19/ruleset v17; definitions 1-18 retain their stored naming and profile behavior.
- Staff names are reproducible from a dedicated stable draw purpose without shifting gender, guest names, hunger, fatigue, thirst, recreation, or other profile draws.
- Existing API, UI, and staff decision packet fields continue to carry `Person.name` alongside typed job titles and departments.
- Faker remains pinned by the project dependency; current persisted values are not recreated after Run startup.
