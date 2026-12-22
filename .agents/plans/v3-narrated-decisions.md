# V3 narrated decisions

## Goal

Send a bounded, person-scoped Qwen scene alongside the unchanged frozen D1 packet so the decision provider can interpret the person's situation and available recorded history. Keep engine-owned options, mechanics, and outcomes authoritative. Use raw structured D1 input whenever narration is unavailable, invalid, unsupported, or ambiguous.

## Ownership and boundaries

- `V3ChoiceRequest` owns its frozen packet and one durable, bounded narration result. Provider attempt history belongs to `ProviderInvocation` and `ProviderSubmission`.
- `world/v3/presentation.py` owns the typed projection, Qwen request, semantic validation, saved-scene reuse, and raw fallback. `world/v3/choices.py` owns D1 delivery and answer application. The Run worker owns fencing and orchestration.
- Qwen receives only the current person's frozen situation and bounded earlier applied choices for that same person. It cannot add or change option identities or mechanics.
- Generated personal beliefs and belief revision/history are deferred. Existing recorded evidence and decisions may inform the narration, but Qwen-created belief state is not persisted or required.
- Every provider call runs outside SQL transactions. Submission start/finish and scene/D1 state changes use Run-first fencing. Unknown delivery is ambiguous and never silently resubmitted. A committed scene may be reused after recovery.

## Capability sequence and acceptance

1. Reconcile v3 packet, provider ledger and historical read contracts; keep the experimental spike worktree untouched.
2. Extend the shared provider ledger for v3 choices with exact-one-source relational integrity and versioned recovery while preserving historical v2 rows and reads.
3. Add typed owner-scoped scene generation, semantic validation, bounded typed same-person applied-choice context regardless of earlier narration outcome, durable scene reuse, and raw structured fallback.
4. Pass the scene alongside the raw frozen packet to D1. Preserve option identity, stale-choice checks, owner fencing, one Qwen submission and one D1 submission per logical invocation.
5. Prove failure-first behavior for privacy, unsupported packets, invalid narration, scene reuse, ambiguous calls, stale owners, two-connection MySQL fencing, and D1 receipt. Inspect representative guest and staff packets for grounded prose and verify the actual local Qwen destination.
6. Verify a representative live Qwen-to-D1 Run, provider reconciliation, applicable CI, and independent review before any integration decision.

## Stop conditions

Stop if a provider POST cannot be durably reserved under the current owner and source revision. Stop automatic recovery while a POST is started or ambiguous. Do not publish if the Run revision, decision-state version, packet digest, choice status, or fencing generation changed. Preserve historical Runs, studies, user data, and the Django/React shell. Keep main untouched until the full v3 gates are met.
