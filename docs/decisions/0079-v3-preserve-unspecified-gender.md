# ADR-0079: Preserve unspecified gender in v3 decision context

- Status: Accepted
- Date: 2026-12-26
- Supersedes: None
- Amends: [ADR-0061](0061-narrated-v3-decisions.md)

## Context

Persisted v3 people use `gender="unspecified"` when the scenario has not assigned a gender identity. Several v3 decision-packet builders replace that value with `nonbinary`, so the typed provider input can claim an identity the stored profile does not contain. The narrator projection already omits unspecified gender, but its typed boundary must remain aligned with the packet semantics.

## Options considered

- Continue mapping unspecified to nonbinary. This keeps the current narrow packet enum but invents identity.
- Reject unspecified v3 packets. This prevents invention but makes valid persisted profiles unusable in decisions.
- Preserve the stored value in structured decision packets and omit it from narrative input. This keeps the packet faithful while preventing narration from presenting an unsupported identity.

## Decision

V3 decision packets preserve `Person.gender` exactly, including `unspecified`, and typed validation accepts that existing stored value. Structured D1 provider input receives the preserved value. The narrator's owner-scoped projection omits `unspecified`, as it does other absent fields. No code may reinterpret unspecified as nonbinary or infer gender from another person field.

This decision does not change profile generation, mechanics, known identity values, or historical frozen packet contents. Existing persisted choices remain the record that was actually saved; the corrected projection applies to newly frozen choices.

## Consequences

- Decision-provider inputs cannot fabricate a gender identity from an unspecified profile.
- The shared `PersonState` validator permits the persisted unspecified value, while known gender labels remain valid and unchanged.
- Narration has no gender field when the source profile is unspecified, so it cannot repeat or reinterpret an unsupported classification.
- No migration is needed because the persisted `Person.gender` value is already supported by the domain model.
