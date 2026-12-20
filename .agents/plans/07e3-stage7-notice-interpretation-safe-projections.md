# Stage 7: safe projections for notice interpretations

**Status:** Draft JIT for review and manager sequencing only. No implementation or API behavior change is authorized by this document.

> **Manager disposition (2026-12-17):** Stage 1 run closeout and evidence are not dependencies for this response-only projection. Keep the Stage 7 profile/SQL sequencing gate and refresh this JIT against exact current main before implementation; the source snapshot and implementation details below are historical until that refresh.

**Base:** `main@5dbb2641dd98159b62f1314869557cdcc2b16303`. The trace was reviewed against Stage7 source commit `de4194a`; relevant runtime files are unchanged through the current base. The source-level evidence and exact file hashes are recorded in `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\notice-interpretation-projection-trace-2026-12-14.md` (SHA256 `FA2288D046CA39C7676A6E036FD45FC8E6583A4CE747FFD8540B031EE81F4085`). Its fresh independent read-only review passed.

## Finding

`NoticeInterpretationResult.as_payload()` includes the reader-specific prompt and provider-attempt records. The service persists that payload inside a `notice_read` event and as owner Evidence. Run detail and cursor-paged run events return the event payload; person detail returns the evidence value. A pending frozen decision packet can also include the evidence. This is a confirmed source projection path, not proof of exposure beyond the existing API perimeter or of an effect on a person's behavior.

This JIT covers only notice interpretation. Notice generation has a separate `notice_posted.payload["generation"]` path with prompt/attempt data (`NoticeGenerationResult.as_payload()` and the `POSTED` persistence branch); run detail and cursor event projections also return that event payload. The interpretation trace and this plan's tests do not cover generation. Track it separately before making any general claim that notice prompts or provider diagnostics are absent from API responses.

## Goal and boundary

Remove internal interpretation prompts, reader-context text and provider/debug attempt fields from operator-facing API projections while retaining enough source-linked information to inspect the reader's concise understanding. Apply the same projection policy to new and historical persisted rows.

This is projection minimization only:

- Do not change `Evidence`, `WorldEvent` or `DecisionRequest` storage, rewrite old rows, or add a migration.
- Do not alter the frozen packet used by providers, deterministic rule evaluation, interpretation generation, provider order, or any simulation decision/outcome.
- Do not define how interpretations become typed current beliefs or affect eligibility. Stage 3 owns that design.
- Do not claim that the existing API enforces caller identity or owner authorization. This change does not create an access-control system or remove sensitive values from raw database storage.

## Proposed projection contract

Define one typed allow-list policy for notice interpretation and implement separate projectors for the evidence/pending-packet shape and the world-event summary shape. Reuse the policy across these distinct response types rather than forcing them through one shared serializer. Preserve existing response shapes outside this predicate.

- **Person detail `known_evidence`:** keep the notice text, `best_understanding`, and `uncertainty`, plus the existing evidence source, learned/effective times, and source event sequence. Do not include `prompt`, `provider`, `model`, `fallback_reason`, `attempts`, response/error text, keys, or unrecognized nested fields. Do not add interpretation details to person event-history streams; their event payload remains omitted.
- **Run detail and cursor event pages:** return only event identity/time, board and source-notice references, and `interpretation_recorded`, a boolean derived only from whether the stored interpretation object is present. It must not imply that a person understood, believed or acted on the notice, or that a provider succeeded. Do not return the reader's interpretation or provider diagnostics in a world-event payload. The referenced posted-notice event remains the source for public notice wording.
- **Pending decision packet in run detail:** sanitize only the response copy of `known_evidence` values for this predicate. Leave the persisted `DecisionRequest.packet` byte-for-byte unchanged so retries, model inputs and replay retain their existing behavior.
- **Other predicates/events:** preserve their current contracts; no generic recursive scrubber or arbitrary truncation policy.

If any allow-listed field is malformed, omit that field rather than passing through its original object. Do not infer an interpretation from a missing, malformed or failed provider result.

## Likely source and test seams

Confirm these locations against the exact implementation branch before editing:

- `world/services.py`: event and run-detail serialization (`serialize_run`), pending decision packet projection, and person-detail evidence serialization (`serialize_person`).
- `world/history_views.py`: cursor-paged run-event response assembly. Person event-history remains payload-free and must not gain interpretation fields.
- Historical endpoint-test layout at this trace's source base: `world/test_api.py`, `world/test_history_api.py`, and `world/test_person_history_api.py`. After PR #358, the history suites are package-local at `world/history/tests/test_history_api.py` and `world/history/tests/test_person_history_api.py`; the remaining composite Run/People cases are mapped by the candidate JIT for the planned PR #359. The Stage 7 source trace itself remains historical pending a current-base refresh.

No schema/migration or frontend change is expected. If the UI currently relies on event interpretation text, revise it to follow the source event and person evidence response; do not re-add private interpretation fields to run events.

## Falsifiable validation

Use a persisted fixture whose interpretation contains unique sentinels in prompt/reader context, provider/model, fallback reason, attempt response and arbitrary unknown fields. Assert through actual endpoints that none of those interpretation sentinels appear in run detail, paged run-event history, person detail `known_evidence`, or the current pending-packet response. Assert the person response retains only the declared understanding/uncertainty and source/effective-time provenance, while event identity and posted-notice linkage remain inspectable. Assert person event-history continues to omit event payloads and does not gain interpretation fields. Do not assert that generation sentinels are filtered by this implementation; verify that separate gap with its own trace and tests.

Prove the endpoint test detects unsafe passthrough by temporarily bypassing the projection helper and observing the sentinel assertion fail, then restore the implementation and rerun the focused tests. Also assert the stored `DecisionRequest.packet` is unchanged by API serialization. Avoid tests that only assert the helper's implementation shape or repeat the same filtering logic in the expected value.

## Review focus

1. Does each in-scope read path use the shared allow-list, including old rows and pending frozen packets?
2. Can arbitrary attempt/error/model fields still leak through a nested run-event or person-detail response, while person event-history stays payload-free?
3. Does endpoint serialization leave persisted frozen packets and replay inputs unchanged?
4. Does an empty/failed/malformed interpretation remain unknown, without inventing understanding?
5. Are source notice text, reader identity and other person's evidence handled according to the existing API contract without broadening disclosure? Is notice-generation payload exposure kept clearly outside this plan and independently tracked?

## Acceptance and sequencing

- Fresh exact-head independent review passes; focused endpoint tests pass and the bypass mutation fails for the expected sentinel leak.
- The stored packet and simulation outcomes are unchanged by projection. No provider or long-run study is needed to establish that property.
- Feature-map and roadmap record the implementation only after merge; retain the current finding as source-level evidence until the review and tests close it.
- Keep this implementation after the manager's current Stage 7 profile/SQL sequencing gate. It may be implemented without a simulation run once admitted, since the scope is a read-only response projection.
- No ADR is proposed for this read-model-only change. If implementation instead changes persisted evidence, event schema, packet inputs or replay, stop and write a new JIT/ADR before that scope.
