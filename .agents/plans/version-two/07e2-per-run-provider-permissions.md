# Stage 7: per-Run provider permissions

**Status:** Design/JIT preparation only. No runtime, UI, schema, model or run changes are authorized by this plan. Implementation is sequenced after the currently held Stage 7 profile and SQL-diagnostic work reaches closeout and receives a fresh manager slot.

**Base:** `main@108f30ea83ace9b44cb7ce4d0b11c8a0f69b5fa5`. Runtime source at `main@e78550125c7d2cdc6046098b02346ff9bee670e5` is unchanged by the intervening documentation commits. Re-refresh and exact-review this plan immediately before implementation.

## Goal

Let a user select, when creating a Run, which supported provider capabilities may be used for that Run. All supported capabilities default to enabled. A provider may only be invoked for a task it supports; permissions must not turn into a generic provider-routing bus. When every capability is enabled, current behavior and provider order remain unchanged.

This is a per-Run permission snapshot, not a global server/provider setting. A Run's permission snapshot is immutable after creation, serialized for inspection and used during replay/diagnostics. Current provider readiness remains a separate, time-varying fact.

## Current behavior and evidence boundary

- `Run.provider` currently selects the decision-choice mode (`scripted`, `system_one` or `jev`). `provider_for()` maps these modes to deterministic Scripted, System One with Jev fallback, or direct Jev respectively.
- System One currently tries local D1 first, with its bounded attempts/deadline and hosted Jev fallback. Explicit `jev` runs call hosted Jev directly. `scripted` runs choose options deterministically.
- Notice generation and notice interpretation are separate language tasks. `_prepare_completed_notice_generation()` and `_prepare_completed_notice_interpretations()` call `world.communication.generate_notice()` / `interpret_notice()` during advance, independent of `Run.provider`. Those helpers try local Qwen and then configured hosted fallback.
- There is no per-Run provider-permission snapshot today. Run creation accepts only the decision mode. Environment/provider readiness and the language-task fallback chain therefore determine which configured endpoints can be contacted.
- Decision attempts are linked to the frozen request through `DecisionRequest.provider_evidence`. Language evidence is inconsistent: successful notice posting persists text/claims but drops generation attempts; a notice-read event persists the interpretation payload, which currently includes prompt and attempt details. The provider-permissions implementation must replace this with safe task-linked attempt metadata and must not persist prompts, reader context, raw response bodies, raw errors or credentials.
- The Stage 7 profile JIT now instruments language attempts separately. Keep its instrumentation and acceptance independent from the permission mechanism; `provider=scripted` means scripted decision choices, not automatically provider-free language tasks.

## Proposed Run contract

Keep the existing `Run.provider` decision mode. Add a typed, normalized `provider_permissions` snapshot to Run creation and serialization. Preferred initial capabilities:

1. `system_one_decisions`: permits local D1 attempts for decision-choice work.
2. `jev_decisions`: permits direct Jev choice work and Jev fallback when the selected decision mode allows it.
3. `qwen_language_tasks`: permits local Qwen notice-writing and notice-interpretation work, including its configured language fallback chain.

Omitting `provider_permissions` on Run creation normalizes to all `true`. Partial objects normalize omitted supported keys to `true`; reject non-boolean values and unknown keys. Store the full normalized snapshot, not the sparse request. Existing Runs migrate to all-enabled permissions so their behavior does not silently change. Do not add a Run update path for permissions.

**Open design decision before implementation:** whether hosted Qwen fallback needs its own fourth permission (`hosted_language_fallback`) separate from `qwen_language_tasks`. Recommendation: make it separate to distinguish local processing from external language-task data egress; default it to `true` to honor the all-enabled default. The JIT review must settle this explicitly. The current hosted Jev decision permission remains distinct from hosted Qwen language fallback.

Expose the normalized settings in run detail/list and the create-run UI. In `frontend/src/App.jsx`, the existing new-run provider selector is sourced from `/api/decision-providers/`; the request body is built in `frontend/src/scenarioSelection.js`. Add clear task-specific controls next to that existing selector. Display the immutable selected permissions when inspecting a created Run. Do not imply that a readiness indicator is a permission or that a permission guarantees provider availability.

## Routing rules to decide and implement

- With all permissions enabled, preserve the exact existing path: System One mode uses D1 then Jev under current limits/deadline; Jev mode calls Jev directly; Scripted mode uses deterministic choices; eligible language tasks use local Qwen then configured hosted Qwen fallback.
- With `system_one_decisions=true` and `jev_decisions=false`, a System One decision can try D1 but must not call hosted Jev after D1 failure. Preserve the existing typed failure and evidence.
- With `system_one_decisions=false` and `jev_decisions=true`, do not contact D1. **Resolve whether Jev is allowed as the sole permitted decision provider in System One mode or only as fallback after an actual D1 attempt.** Recommendation: allow Jev as the sole remaining permitted provider, and persist that D1 was skipped because it was not permitted so it cannot be misreported as an attempted fallback. If direct-vs-fallback semantics make this ambiguous, require explicit `provider=jev` instead; do not silently relabel the request.
- With both decision capabilities false, make no provider request and return a stable typed `no_eligible_provider` outcome. Do not choose an engine option or apply a boundary. Preserve the frozen request and enough diagnostics to explain that the immutable Run configuration has no eligible decision provider. An operator must create a differently configured Run; do not mutate the existing permission snapshot.
- `provider=jev` with `jev_decisions=false` has no eligible decision provider and sends no request. `provider=scripted` always uses Scripted for choices and never calls D1/Jev for choices, regardless of those two permission flags. Qwen language tasks remain independent: with all-enabled defaults they may still run on a scripted-choice Run. Turning the Qwen permission off must suppress both local and hosted language calls without fabricating wording or an interpretation.
- For a notice-writing task with no permitted language provider, record a typed `provider_not_permitted` failure and leave the existing manager task paused/owned according to current mechanics. Do not publish a synthetic notice or claim that the task succeeded.
- For notice interpretation with Qwen disallowed, the physical read activity may still complete. Persist that interpretation was unavailable due to permission, and create no interpretation belief/evidence; do not represent missing interpretation as neutral or as a failed physical read.
- Distinguish `not permitted`, `not ready/unavailable`, `attempted and failed`, and `answered`. Permission filtering occurs before transport creation, and must not alter provider readiness or global credentials.

## Attempt attribution and privacy

- Keep decision attempt evidence attached to each `DecisionRequest` and identify which Run permission snapshot governed it.
- Record language task type, provider category/model identifier, attempt order, outcome, elapsed time and safe usage counts on the corresponding notice-generation or notice-read event. Persist no prompt, reader facts, raw text response, arbitrary exception string, API key, authorization header or unrestricted model value. Normalize provider/model values to strict allowlists with `unknown` fallback.
- Preserve the user-visible notice text and validated interpretation where the domain needs them, but separate them from attempt telemetry. Remove the current prompt/raw-attempt leakage from persisted `NoticeGenerationError` and notice-interpretation payloads as part of this slice; test that private reader context cannot be recovered from serialized event history.
- Keep provider permission and provider attempt records distinct: a disallowed provider has no transport attempt. Any “skipped due to permission” explanation is typed routing evidence, not an attempt.

## JIT implementation and validation gates

1. After Stage 7 profile/SQL diagnostic closeout, refresh from current main, inspect this design against the then-current run-create, provider and communication paths, resolve the two open questions above, and write the exact implementation JIT. Do not begin implementation based only on this preparation document.
2. Add strict typed permission validation, immutable Run persistence/migration, API create/detail/list serialization and UI creation/inspection. Default old and omitted configurations to all enabled.
3. Apply permission gates at both decision-provider selection and language-task invocation. Keep a typed no-eligible-provider outcome and current engine ownership, retry and causal semantics.
4. Replace unsafe language prompt/attempt persistence with safe typed, source-linked task evidence. Preserve existing domain text and interpretation only where needed.
5. Use mocked transports only for initial code validation. Falsifiable negative tests must prove a forbidden D1, Jev or Qwen transport is never called. Test all-enabled call order against current behavior, D1-without-Jev failure, direct Jev disallowed, no-eligible-provider handling, scripted choice with independent Qwen permission, local Qwen success, local failure plus permitted hosted fallback, hosted fallback denied, notice-write pause semantics, read-without-interpretation semantics, Run immutability, serialization privacy and replay without duplicate calls. Demonstrate at least one negative test failing when its provider gate is deliberately bypassed, then restore the code.
6. Obtain a fresh independent exact-head review and required checks. Before any real-provider run, prepare a separate reviewed study JIT, recheck resource/model/credential status, and get an explicit manager slot. Do not load/unload models, change Ollama settings or send prompts during this design-only phase.

## Acceptance

- New Runs expose a strict immutable permission snapshot and all-enabled defaults; existing Runs retain current behavior.
- Provider order and permissions are distinct, visible and attributable. No transport is called for a disallowed provider; no silently substituted provider or engine choice hides an empty eligible set.
- Scripted choices and Qwen language work remain separate capabilities. Language generation and interpretation can be independently disabled without falsely marking notices/read interpretations as successful.
- Provider attempts are recorded with source/task attribution and safe normalized metadata. Prompts, reader-specific context and credentials are absent from persisted event detail/history.
- Mocked tests prove both permitted routing and forbidden non-call behavior. Real-model use is neither required nor authorized by this design-only plan.
