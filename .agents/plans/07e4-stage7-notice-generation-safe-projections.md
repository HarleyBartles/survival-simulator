# Stage 7: safe projections for notice generation

**Status:** Draft JIT for manager sequencing and exact review only. No implementation or API behavior change is authorized by this document.

> **Manager disposition (2026-12-17):** Stage 1 run closeout and evidence are not dependencies for this response-only projection. Keep the Stage 7 profile/SQL sequencing gate and refresh this JIT against exact current main before implementation; the source snapshot and implementation details below are historical until that refresh.

**Base:** `main@5dbb2641dd98159b62f1314869557cdcc2b16303`. The read-only trace is `Z:\_agent-scratch\survival-simulator\stage7-current-main-profile\notice-generation-projection-trace-2026-12-14.md` (SHA256 `F2B91811F72151333CF79CD54BBED90267A0A9B399D3EB04FC62C663D939B81F`), independently reviewed PASS. Runtime source is unchanged through the current base.

## Finding

`NoticeGenerationResult.as_payload()` contains public notice text plus provider/model, prompt, fallback reason and attempts, whose attempt fields include raw response, generated text, error code, latency and usage. `advance_run()` persists the full generation object in `notice_posted.payload["generation"]`. Run detail and cursor-paged run-event responses return event payloads. This is a confirmed source response path, not evidence of deployed/public access or exploitation.

## Goal and boundary

Keep the generated public notice and its source/claim links inspectable while preventing provider-internal generation prompt, raw response, error and attempt details from appearing in broad run/event API projections.

- This is API response filtering only. Leave the persisted `WorldEvent.payload` unchanged; do not add a migration, rewrite history, or change generation/provider behavior.
- Do not filter or suppress the posted notice's public `text`, its `claim_ids`, or `source_event_sequence`.
- Do not add notice-generation content to person event-history; its existing payload-free contract remains.
- Do not claim that API caller authorization or raw database confidentiality is solved.
- Do not broaden this plan to notice interpretation or per-Run provider permission behavior. Keep [07e3](07e3-stage7-notice-interpretation-safe-projections.md) separately reviewed and sequenced.

## Proposed projection contract

Extend the typed `WorldEvent` response projector for `NoticeEventName.POSTED` to return only existing event identity/time/actor/location/causal links and an allow-listed payload summary. Retain the posted notice's existing `notice_id`, `task_id`, `board_id`, `audience`, public `text`, `claim_ids` and `source_event_sequence` fields. Omit the entire `generation` object, including provider/model, prompt, fallback reason, attempts and unknown nested fields.

Apply the same projector to `serialize_run` and cursor-paged run-event responses. Person event-history remains payload-free. Keep persisted event data untouched so this API change does not alter replay inputs or simulation decisions.

This JIT expects to reuse the event projector/policy introduced by 07e3 if that plan is implemented first. If implementation order changes, inspect the merged helper and refresh this JIT; do not create duplicate sanitizers or assume 07e3 has merged.

## Likely source and test seams

Verify at the exact implementation base before editing:

- `world/services.py`: `serialize_run` event payload projection.
- `world/history_views.py`: `_event_payload` used by cursor-paged run-event responses.
- `world/test_api.py`: notice posting and run-detail response tests.
- `world/test_history_api.py`: event-page payload contract and cursor paging tests.

No person serializer, schema, migration, UI, provider transport or engine behavior change is expected.

## Falsifiable validation

Create a persisted posted-notice fixture whose `generation` object includes distinct sentinels in prompt, provider/model, fallback reason, raw response, error, usage and unknown fields. Call run detail and cursor-paged run-event endpoints. Assert no generation diagnostic sentinel is present, while public notice text, claim IDs, source event sequence, event identity/time and causal links remain present. Assert the stored `WorldEvent.payload["generation"]` is unchanged by serialization. Retain the person event-history payload-free assertion.

Prove the endpoint test detects unsafe passthrough by temporarily bypassing the projector and observing the sentinel assertion fail, then restore the code and rerun focused tests. Avoid tests that merely duplicate the projector's allow-list as the expected implementation shape.

## Review focus

1. Are both broad run/event response paths using the same typed event projector?
2. Can any prompt, response, provider, error, usage or unknown generation field still leak through nested event JSON?
3. Does filtering preserve posted notice text and its source/claim/causal links?
4. Is persisted generation evidence unchanged, with person event-history still payload-free?
5. Is the implementation sequenced with 07e3 without duplicating or assuming an unmerged projector?

## Acceptance and sequencing

- Fresh exact-head review passes and the focused endpoint tests pass; bypass mutation fails for the expected sentinel leak.
- Only response JSON changes. Stored events, generated notice text, frozen decisions and outcomes remain unchanged.
- Keep implementation behind the current Stage7 profile/SQL and manager sequencing gates. No simulation run or provider call is needed once admitted.
- No ADR is proposed for a read-model-only change. If implementation changes stored history, packet inputs or generation behavior, stop and create a new JIT/ADR.
