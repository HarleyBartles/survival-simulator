# ADR-0064: Defer generated v3 belief persistence

- Status: Superseded
- Date: 2026-12-22
- Supersedes: [ADR-0063](0063-v3-owner-private-personal-belief-memory.md)
- Superseded by: [ADR-0065](0065-persist-optional-v3-personal-beliefs.md)
- Amends: [ADR-0061](0061-narrated-v3-decisions.md)

## Context

The accepted v3 narrator and sleep slices need reliable person-scoped Qwen context, stable option identity, raw D1 fallback and fenced recovery. They do not need Qwen-generated belief rows to establish those behaviors. A proposed persistent belief model adds packet, migration, privacy, correction and recovery contracts before live evidence shows that this complexity is needed. The current first-hotel invariants already defer generated belief state.

## Options considered

- Persist generated beliefs now and require a real same-person Qwen belief to reach a later D1 choice. This would test a richer memory design, but would make narrator and sleep delivery depend on low-frequency, optional model output.
- Keep generated belief persistence out of the current narrator and sleep implementations. Validate typed same-person choice history, relevant recorded experience and ordinary narrated decisions first; consider a separate bounded exploration only when concrete evidence justifies it.

## Decision

Generated personal beliefs, their packet fields, persistent rows, revision/retraction semantics and same-person D1 continuity are deferred. They are not an implementation or acceptance gate for the v3 narrator or sleep/nap capabilities. Do not force beliefs from hunger, fatigue, sleep, staff work or repeated experience.

Continue to keep Qwen input person-scoped and typed, retain bounded applied-choice history and existing owner-scoped recorded evidence, and pass the unchanged raw frozen packet and engine-owned choices to D1. Qwen may describe a person's situation and choices; it does not write durable beliefs or alter mechanics. Any future belief-state design is a separate exploration and requires a fresh user-approved scope and its own plan and architecture review.

## Consequences

- Narrator and sleep acceptance can be tested with valid Qwen scenes and D1 choices even when Qwen returns no structured belief.
- No belief migration, generated-belief state or correction ledger is required by the current first-hotel slice.
- Owner-scoped recorded experience and applied-choice history remain available as factual personal history, distinct from beliefs.
- A future belief exploration will need to demonstrate a concrete benefit and define its privacy, provenance, revision and recovery boundaries before persistence is implemented.
