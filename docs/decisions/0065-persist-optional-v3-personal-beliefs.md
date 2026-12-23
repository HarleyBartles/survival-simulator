# ADR-0065: Persist optional owner-private v3 personal beliefs

- Status: Superseded
- Date: 2026-12-22
- Supersedes: [ADR-0064](0064-defer-generated-v3-belief-persistence.md)
- Superseded by: [ADR-0066](0066-defer-belief-persistence-from-first-hotel.md)
- Amends: [ADR-0061](0061-narrated-v3-decisions.md)

## Context

ADR-0061 keeps Qwen narration person-scoped and gives D1 the unchanged engine-owned packet. ADR-0064 deferred generated beliefs while narrator and sleep behavior was established. The v3 rebuild now requires a person's plausible, possibly mistaken interpretation to persist with provenance and uncertainty and to be available in that same person's later Qwen and D1 context. The user has directed that this state be implemented. A belief remains distinct from evidence about the world, another person's knowledge, or a mechanical fact.

## Options considered

- Keep generated beliefs in prose only. This avoids relational state, but cannot reliably carry a person's interpretation into later frozen D1 choices or support durable correction history.
- Store beliefs in a mutable person JSON field. This is simple, but loses the source submission, exact input, revision history and transaction boundary that make the belief interpretable and recoverable.
- Persist optional append-only owner-scoped belief records tied to an applied choice, exact Qwen input and provider submission, then freeze a bounded active subset into later same-person packets. This adds a model, migration, input size and privacy checks, while preserving history and keeping belief output optional.

## Decision

Qwen may propose zero to two personal beliefs and zero to two retractions from one typed owner-scoped input. Empty output is valid. A proposal is subjective and may be mistaken; it has no direct mechanical effect and never becomes `Evidence`, a world event, global notice understanding or a world fact. A proposal must name exact source IDs present in that saved input and records its owner, Run, originating choice and Qwen `ProviderSubmission`, input digest, uncertainty, model/prompt version and simulation time.

Save the typed scene and proposals on the frozen choice after the provider response. Commit belief rows only atomically with application of the answered choice under the Run-first lock and fencing protocol. Raw fallback, invalid narration, stale choices and unapplied answers create no belief rows. Applying a saved scene after recovery cannot create duplicate rows. Revisions create a new row linked to the named active same-person predecessor and mark that predecessor superseded. Retractions preserve the original row and its source and mark it retracted. Both operations validate their exact owner input and target status before commit.

Freeze at most five active beliefs for the current person into each later v3 raw D1 packet in deterministic order; pass the same owner's bounded belief and applied-choice history to Qwen. Preserve all rows for provenance. Neither selection bound claims that older beliefs are false or forgotten. Other people's identifiers or state never enter this person's packet. Public Run, study and historical v2 projections omit these records.

Use the existing version-2 provider-attempt contract: one `ProviderInvocation` has exactly one v3 choice source, with one write-ahead `ProviderSubmission` per Qwen and D1 POST. Bind proposals to the exact Qwen submission and saved input. Keep provider calls outside SQL transactions, recheck Run revision, decision-state version, choice state, packet/input digest and owner generation at each durable transition, and never automatically retry an ambiguous POST.

## Consequences

- A later same-person decision can account for a prior interpretation without treating it as truth or changing engine eligibility and outcomes.
- Empty Qwen belief output requires no write; belief creation is not forced by a pressure, activity or repeated experience.
- Corrections, retractions and original provenance remain reviewable after active-memory selection changes.
- Belief rows, typed packet fields and saved narrator input add storage, query, migration and privacy costs; owner-scoped builders and existing public projection boundaries must remain explicit.
- Exact source validation establishes provenance, not semantic truth. Grounding, live provider destination and recovery require representative evidence and honest reporting.
