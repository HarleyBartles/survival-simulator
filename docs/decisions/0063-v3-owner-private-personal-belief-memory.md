# ADR-0063: Persist bounded owner-private v3 personal belief memory

- Status: Superseded
- Date: 2026-12-22
- Superseded by: [ADR-0064](0064-defer-generated-v3-belief-persistence.md)
- Supersedes: None
- Amends: [ADR-0061](0061-narrated-v3-decisions.md)

## Context

ADR-0061 establishes a typed Qwen scene alongside the frozen raw D1 packet and permits bounded same-person applied-choice context. Recent Qwen experiments show plausible personal beliefs can help carry an individual's interpretation from one situation to a later decision. Such beliefs may be mistaken and must remain distinct from recorded world facts, global notice understanding, and another person's private state. Qwen output also crosses an external provider boundary, so belief persistence must follow the saved-scene, submission-ledger, Run-lock and fence protocol.

## Options considered

- Keep generated beliefs entirely in scene prose. This avoids state writes, but a person's prior interpretation cannot reliably reach their later D1 decision or be revised with provenance.
- Store belief text in the mutable `Person` JSON profile. This is compact, but erases correction history and does not bind belief sources to the exact Qwen input or provider submission.
- Persist append-only, owner-scoped belief revisions linked to the saved scene and originating choice, and project a bounded current subset into later same-person Qwen and D1 packets. This adds relational state, migration and privacy tests while preserving correction history and exact provenance.

## Decision

For v3, Qwen may propose zero to two personal beliefs when the person's current situation and supplied history support them. An empty result is valid. Each accepted proposal stores its owner, Run, originating choice and Qwen presentation submission, bounded claim and uncertainty, exact source-reference IDs, source-input digest, model/prompt version, and simulation time. A belief is subjective and may be wrong; it is not world evidence and has no direct mechanical effect.

Persist generated beliefs atomically with application of the choice that owns the saved scene. Raw fallback, invalid narration, stale choices and unapplied answers create no belief state. A correction names one currently projected same-person belief and creates a new immutable row linked by `revision_of`; a retraction changes the old belief's status but preserves its text, source and origin. Revisions and retractions are accepted only when their source IDs refer to the exact saved owner input and their target belongs to the same Run and person.

Keep a deterministic, bounded projection of at most five active personal beliefs in each later frozen D1 packet and at most five earlier applied-choice history entries in Qwen input. Project at most two originating belief updates per history entry. The rows and correction chain remain durable; the selection is an input-size bound, not proof that unselected beliefs are false or forgotten. Both Qwen and D1 receive only the current person's selected memory. D1 also receives the unchanged engine-owned option set and remains the sole chooser.

The scene, belief rows, and scene provenance commit in the choice-application transaction under the Run-first owner/fence protocol. Reusing a saved scene cannot recreate its beliefs. Existing version-2 provider invocations continue to hold exactly one `V3ChoiceRequest` source and separate Qwen and D1 submissions. An ambiguous provider POST is never automatically retried. Historical v2 ledger rows, Runs, studies and person-state readers remain unchanged.

## Consequences

- A later same-person D1 decision can account for a prior subjective interpretation without elevating it to a world fact.
- Corrections, retractions and prior belief provenance remain reviewable after the currently projected subset changes.
- Scene application and belief writes share one SQL commit and one recovery boundary. A stale owner cannot commit belief updates.
- The structured packet and saved narrator input include private personal content, so only owner-scoped builders may populate them and existing public serializers must omit them.
- Qwen may generate no belief, and source validation does not prove semantic truth. Grounding, provider route and live continuity require representative inspection and evidence.
- The packet contract, migration, storage, input size and provider privacy surface grow. Unsupported narrator inputs continue to use raw structured D1 fallback.
