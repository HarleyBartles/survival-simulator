# ADR-0061: Narrate v3 choices with owner-scoped scenes

- Status: Accepted
- Date: 2026-12-22
- Supersedes: None
- Amends: [ADR-0048](0048-bounded-person-state-history-projection.md) and [ADR-0057](0057-durable-provider-submission-history-and-ambiguous-recovery.md)
- Amended by: [ADR-0063](0063-v3-owner-private-personal-belief-memory.md), [ADR-0064](0064-defer-generated-v3-belief-persistence.md), [ADR-0065](0065-persist-optional-v3-personal-beliefs.md), [ADR-0066](0066-defer-belief-persistence-from-first-hotel.md), [ADR-0079](0079-v3-preserve-unspecified-gender.md)

## Context

V3 gives each person a frozen typed decision packet and keeps the engine authoritative for eligibility, mechanics and outcomes. A concise person-centered scene can make the person's situation and selected choice legible to D1, but generated prose can invent facts or leak another person's private history. A Qwen request also introduces a provider POST before D1, with the same crash and fence concerns as any provider request. Historical v2 provider ledger sources and person evidence must remain readable.

## Options considered

- Send only the raw typed packet to D1. This preserves the current contract, but omits narrative framing.
- Replace the packet with free-form narration. This weakens engine-owned eligibility, source provenance, replay inspection and option identity.
- Send a typed, owner-scoped scene alongside the unchanged frozen packet, retain raw structured fallback, and keep only bounded same-person applied-choice context. This adds a local model call and typed validation while keeping mechanics and provenance inspectable.

## Decision

For v3 choices, Qwen may narrate the person's observed situation and available choices from a typed projection of that person's frozen D1 packet and bounded history of that same person's earlier applied choices, whether or not those earlier choices had a saved Qwen scene. D1 receives the narrated scene alongside the raw frozen packet; the scene cannot add, remove or rename eligible options, determine a mechanical outcome, or override engine checks. The configured decision provider remains the only chooser. Raw structured D1 remains the fallback when narration is unavailable, invalid, unsupported or ambiguous.

Generated beliefs are optional exploratory behavior under [ADR-0066](0066-defer-belief-persistence-from-first-hotel.md), not a narrator or first-hotel acceptance gate. Empty output is valid. Existing branch prototype state remains distinct from recorded world evidence and mechanical state.

Use provider-attempt contract version 2 for new v3 Runs. One `ProviderInvocation` has exactly one `V3ChoiceRequest` source, and each Qwen scene or D1 POST has its own write-ahead `ProviderSubmission` with task, route, model code and owner generation. Keep packets, prose, prompts, responses, person identifiers and provider destinations out of aggregate attempt projections. A committed scene is reusable across worker recovery. A started scene POST that loses its owner becomes ambiguous and is never retried. A D1 POST that started blocks automatic D1 resubmission after ownership loss. Provider calls remain outside SQL transactions and all ledger/source transitions use Run-first fencing.

## Consequences

- Engine eligibility, frozen option identity and mechanical outcomes remain independent of narration quality or provider wording.
- Historical v2 Runs and provider-ledger version 1 retain existing sources and read behavior; v3 version 2 adds the choice source.
- Representative guest and staff grounding, privacy, saved-scene recovery, two-connection MySQL fencing, provider reconciliation, actual local-provider destination and a live Qwen-to-D1 Run must be demonstrated before normal adoption.
- The typed projection, JSON scene persistence and provider submission rows add schema, query and storage costs. Unsupported packet coverage stays visible and uses raw structured fallback.
