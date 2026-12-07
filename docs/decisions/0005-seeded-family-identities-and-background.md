# ADR-0005: Generate and record family identities and background

- Status: Accepted
- Date: 2026-12-07
- Supersedes: None
- Amended by: [ADR-0006](0006-age-aware-child-agency-and-guardian-travel.md)

## Context

The 100-person population needs varied names, ages, genders, family structures and shared history so individual choices can reflect relationships. The scenario is seeded and replayable, while new identity data must not perturb the existing outbreak RNG sequence. Jev sees only a person's own packet, so generated memories and relationship meaning need explicit owners and provenance.

## Options considered

- Keep small hand-written name lists and roommate companion links: simple, but repetitive and unable to describe family roles or background.
- Draw every field from the scenario's shared random generator: compact, but changing profile generation would change infection timing and unrelated simulation events.
- Use a pinned name library, a dedicated deterministic stream, and persist the generated population and memories in the initial snapshot: varied names with stable replay and isolated world randomness.

## Decision

At acceptance, new runs used snapshot version 7 as the only current and supported snapshot. ADR-0006 advances the current snapshot to version 8 and adds child agency and guardian travel; the identity, family, background, deterministic seeding and separate guardian/dependent responsibility choices here remain accepted. Generate 80 guests and 20 adult staff, with 15 children in explicit family groups, 40 guest rooms and directed relationship records. Use Faker pinned to `40.69.0` with English locales and seed an instance-specific random generator from the run seed and generator identifier. Use an additional dedicated `random.Random` stream for party layout, ages, gender, relationship traits and background. Do not consume or replace the simulation mechanics' existing random stream.

Store generated names, profiles, relationships and structured pre-start memories in the initial snapshot. Shared history is copied only to its participants' owner histories with the same event ID and `generated_background` provenance. Replay never calls Faker or reconstructs these facts. The direct Jev Choice contract names family roles and care responsibility; it receives only the current person's relationships and history. Old incompatible local test runs may be cleared rather than migrated.

## Consequences

- Seeds create varied but reproducible populations for the pinned Faker version; changing Faker data or generation rules requires a new versioned snapshot and clearing incompatible test runs.
- Person profiles and background occupy additional snapshot and Jev request space. The existing deterministic history compactor remains owner-local and the request-size guard remains active.
- Trust, relationship importance and guardian responsibility remain separate values. Family roles do not force decisions or grant hidden knowledge.
- Child agency and shared travel are defined by ADR-0006. Temporary care and reunification remain sequenced follow-up work under the family design.
