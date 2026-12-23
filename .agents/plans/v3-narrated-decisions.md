# V3 narrated decisions

- Status: active capability plan on `codex/v3-simpy`
- Base: `e146fdcb` (v2 execution clear-down)

## Outcome

Deliver Qwen narration as person-scoped context alongside the unchanged frozen D1 packet and engine-owned choices. Preserve bounded same-person applied-choice history, privacy, option identity, raw-packet fallback, saved-scene reuse, provider-attempt recovery and the retained Run environment. Generated personal beliefs are optional exploratory behavior already present on this branch; real belief generation or continuity is not an acceptance gate and receives no further implementation in this capability.

## Sequence and acceptance

1. **Person-scoped typed input.** Qwen receives only the current owner's bounded situation, allowed recorded evidence and up to five earlier applied choices. History objects remain typed from projection through validation and rendering. Other people's state, private identifiers, unsupported packet facts and non-applied choices are excluded.
2. **Narration and D1 contract.** Narration is second-person and accompanies the raw structured packet. Qwen cannot add, remove, rename or select engine choices. The configured D1 provider remains the chooser. Unsupported, malformed, unavailable or semantically ungrounded scenes fall back to the exact raw packet without changing option IDs or mechanics.
3. **Fenced provider lifecycle.** A saved valid scene is reused after owner recovery. Qwen and D1 POSTs have separate write-ahead submissions under one choice invocation. Started or ambiguous provider delivery is not silently repeated. Stale revision, decision-state version, packet digest, owner or fencing generation rejects scene/answer writes. Normal committed decisions retain the same SimPy environment.
4. **Representative live path and review.** In an owner-isolated local MySQL Run, observe a real Qwen scene reaching a later D1 request together with the raw frozen packet; record actual model and destination for both providers, option identity and any fallback honestly. Include prior applied choices for the same person and confirm they render without a dictionary-type fallback. Keep generated belief output optional; an empty proposal set is valid. Finish with exact-head independent review, applicable CI and recovery evidence for the whole v3 branch.

## Ownership seams

- `world/v3/narrator_contract.py` owns typed input, response validation and semantic grounding.
- `world/v3/presentation.py` owns scene construction, saved-scene reuse and Qwen submission lifecycle.
- `world/v3/choices.py` owns frozen options, D1 resolution and applied-choice history.
- `world/provider_attempt_history.py` owns write-ahead submission and ambiguous-delivery records.
- `world/v3/persistence.py` and the Run worker own snapshot, fencing, decision-state version and recovery.
- React renders the current person's scene and choices; the API and fenced worker remain authoritative.

## Recovery cases and stop conditions

- A crash after a completed Qwen response reuses the saved scene and does not POST Qwen again.
- A started or ambiguous Qwen POST is surfaced and never repeated automatically; raw fallback is allowed only when delivery is known not to have started.
- A started or ambiguous D1 POST cannot be submitted again after owner loss. Preserve the unresolved state for honest reconciliation.
- A stale owner cannot save narration, answer, choice effects, belief extension state, revision or event.
- Keep engine-generated option IDs and the original packet digest unchanged through narration and provider fallback.
- Stop if a narrator input path indexes typed history as a dictionary or includes another person's private state.
- Generated beliefs remain optional branch behavior and future exploration. Do not require an organically generated belief, persistence, correction or later D1 continuity to accept narration, sleep or the first hotel.

## Validation

Use falsifiable behavior tests for typed prior-choice history, privacy, option preservation, raw fallback, saved-scene recovery, ambiguous provider delivery and stale-owner fencing. Exercise separate Django/MySQL connections for recovery writers. Run a representative real local Qwen-to-D1 Run and report model/destination evidence without generalizing from a small sample. No merge to main before the v3 brief's complete review, exact-head CI and live-run/recovery gates pass.
