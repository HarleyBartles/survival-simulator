# Stage 7a.2: Local System One provider and hosted fallback Implementation Plan

Status: Complete in PR #75, merged to `codex/version-2-simpy` at `00563f4ac00697ffb07c0b538641b3040646e896` after fresh exact-head Luna review found no actionable findings. This implements accepted [ADR-0026](../../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md); it does not claim local/hosted choice equivalence or full-day performance.

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make local Ollama d1 System One the default provider for new runs, use hosted Jev as an explicit bounded fallback, and expose the provider and attempt history without changing the frozen choices or simulation rules.

**Architecture:** Keep the existing `DecisionPacket` and engine-owned eligibility contract. Add one typed provider catalog and a local System One adapter, then wrap that adapter with a fallback coordinator that sends the identical frozen packet to hosted Jev only for explicitly fallback-eligible local failures. Persist ordered provider attempts, usage and the winning provider with each decision; preserve provider calls outside transactions and reuse saved answers after restart. Provider selection is fixed on the run, while provider readiness is exposed separately from database/schema health.

**Tech Stack:** Django 6.1, MySQL, Pydantic 2, React, HTTPX 0.29.0 async transport, Hugging Face Tokenizers 0.23.3 using a locally cached pinned tokenizer asset, local Ollama `POST /v1/systemone`, and the existing hosted Jev route. HTTPX enables cancellation at the absolute chain deadline. The tokenizer library is Apache-2.0; the model tokenizer asset is separately licensed under LFM1.0, so download and verify it into local app data instead of redistributing it in the repository.

**Spec:** [Stage 7a.2 roadmap](../../../docs/v2/roadmap.md#current-sequence), [simulation invariants](../../../docs/v2/simulation-invariants.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0026](../../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), [simulation-modeling skill](../../skills/simulation-modeling/SKILL.md), and the current [local schema/run lifecycle](../../runbooks/local-simulation-schema-and-runs.md).

**Execution Strategy:** `executing-plans` - provider selection, frozen packet serialization, fallback evidence, run persistence and operator inspection share one boundary and must be reviewed together. The nearest alternative, `subagent-driven-development`, would create repeated handoffs across a single provider-to-storage contract; no task is independently deployable. Preserve the existing independent exact-head review before merge.

## Global Constraints

- The engine owns mechanics and option eligibility; each provider may select only one ID from the exact frozen `DecisionPacket`.
- Local System One is the default for newly created runs. Keep scripted decisions for deterministic diagnostics and direct hosted Jev available as an explicit mode; local mode alone automatically falls back to hosted Jev.
- Local and hosted providers receive the same person-scoped packet and option IDs. Never truncate, summarize, reorder, regenerate, or otherwise repack the packet for fallback.
- Keep the existing 75,000-byte Jev request guard. A local failure can fall back only if the same packet passes the existing Jev guard; otherwise persist a visible failed decision and allow normal recovery.
- Retry local calls at most twice total, only for the typed transient or invalid-answer failures selected in Task 2. Do not retry deterministic context refusals. Bound the complete local-plus-hosted chain by the absolute deadline and claim lease specified in Task 2; do not allow a live call to look stale while its provider chain can still be running.
- Do not route a packet to local System One until Task 0 proves context admission for the pinned Ollama/model pair. Successful-response token usage is evidence after inference, not pre-call admission. If exact safe admission and reserved-output handling cannot be proved, stop before enabling the local provider and propose an explicit ADR/roadmap amendment for review.
- Keep network calls outside MySQL transactions. Persist answer and attempt evidence only under the existing claim token. A successful persisted answer is never sent to either provider again; the known response-return-before-persist window can still duplicate an external call and remains visible.
- Provider output cannot alter the world, eligible choices, random seed or simulation time. Provider latency never advances simulation time.
- Do not expose API keys or send another person's private packet data to the UI. Readiness probes must have a short timeout and must not load, download, or invoke the decision model.
- Centralize provider IDs, labels, defaults, supported Ollama version policy, local model, and attempt limits. Keep the Jev packet contract version unchanged because its shape is unchanged; add a real Django migration for persisted `Run.provider` choices/default if the model state requires it. Do not add a second handwritten packet/ruleset version.
- No live guest meals, room service, social model, SLM summaries, context ranking, or simulation behavior changes are included.

## Review Focus

- Unsupported Ollama, unreachable local endpoint, or missing model must report the actual local readiness issue and use hosted Jev only if configured; test each readiness state without invoking a model.
- Local System One supports 2-26 choices. With fewer or more choices, preserve the engine's option list exactly and route to hosted Jev; test 1, 2, 26 and 27 options.
- Context refusal must not cause packet truncation or a changed fallback request; if the exact Jev body exceeds 75,000 bytes, persist failure and do not call hosted Jev.
- Changing the new-run provider selector after a run exists must not change that run's provider. Resolve and automatic playback must use the persisted run choice; test the public API and UI behavior.
- A provider chain that can exceed the claim lease could let a second worker reclaim a live decision. Demonstrate the configured worst-case call duration stays below the lease with margin, or increase the lease and update its operator projection/tests.

## Current Code Seams

- `world/decision.py` contains `ScriptedProvider`, `JevProvider`, `_http_post`, the 75,000-byte Jev guard, and `provider_for()`; Jev builds a structured `state` plus a `choice` question and validates option IDs and a normalized distribution.
- `world/services.py` claims one `DecisionRequest`, releases the transaction for `provider.choose()`, then stores the answer and evidence under the claim token. On failure it currently stores only the provider name and error code. `resolve_decisions()` chooses a provider from `Run.provider` or an internal override.
- `Run.provider` is a `CharField(max_length=16)` defaulting to `scripted`. The run-create API accepts `scripted` or `jev`; the resolve API currently accepts a per-call override.
- `DecisionRequest.provider_evidence` already stores JSON, and frozen packets/answers already persist. No new attempt table is required for this bounded slice.
- The React provider selector currently defaults to scripted and is reused by new-run creation and every resolve request, so the displayed selector can disagree with a run's recorded provider.
- `GET /api/health/` is a database/schema readiness check. Do not make it wait on Ollama; add a separate bounded provider-readiness surface.
- The supported System One docs expose usage on successful calls but no public model-specific tokenizer endpoint. The pinned [Ollama 0.40.21 SystemOneHandler](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go) documents a 1 MiB text/schema byte cap for d1 and contains a TODO to check token limits before prompt construction. That is not proof of context admission, output reservation, or non-truncation. Do not infer safe admission from configured context, request bytes, or post-call usage alone.

## Provider contract to implement

Keep all provider identifiers and display metadata in one typed catalog, for example:

```python
class DecisionProviderCode(StrEnum):
    SCRIPTED = "scripted"
    SYSTEM_ONE = "system_one"
    JEV = "jev"
```

The catalog declares the new-run default (`system_one`), labels, direct provider availability and the fallback relationship. `Run.provider`, API validation, `provider_for()`, provider API output and tests consume that catalog; React builds its selector from the API response.

Persist provider evidence in a typed, JSON-serializable shape with ordered attempts and a winner, such as:

```json
{
  "requested_provider": "system_one",
  "attempts": [
    {"provider": "system_one", "model": "d1:3b", "outcome": "context_limit", "elapsed_ms": 410},
    {"provider": "jev", "model": "jev-latest", "outcome": "answered", "elapsed_ms": 930}
  ],
  "winner": {"provider": "jev", "model": "jev-latest", "usage": {}}
}
```

Actual evidence includes attempt count, error code when present, server-reported token usage when present, and choice probabilities. It never includes credentials. It must also be saved on terminal provider failure, not only success.

## Tasks

### Task 0: Prove safe local context admission before enabling the provider

**Files/evidence:**
- Add a bounded spike script/report under `Z:\_agent-scratch\survival-simulator` (do not add the raw run receipt to the repo).
- If a reusable admission implementation is proven, add its focused tests in `world/test_decision.py` as part of Task 1.

**Interfaces:**
- Consumes: the exact frozen System One request produced by the shared Jev packet builder, the configured d1 model/context, and the pinned supported Ollama server.
- Produces: either a verified admission contract that reserves output context and proves the exact request is not silently truncated, or a no-go requiring an explicit ADR/roadmap amendment before provider implementation.

- [x] Reproduce the spike on Ollama `0.40.21` and exact `d1:3b` model; record the actual server version, model digest/identity, loaded context, and request/response usage. The user's installed Ollama 0.32.1 is not a valid target for this proof. No later Ollama version is supported by this evidence unless its model digest, template and context behavior are reverified.
- [x] Inspect the pinned request path from the HTTP handler through d1 prompt preparation and scoring. Establish how prompt tokens are counted, whether overflow is rejected or truncated, and how much output context the System One response consumes. The 1 MiB request-byte cap and `usage.input_tokens` reported after success do not, by themselves, establish these properties.
- [x] Exercise exact frozen-packet requests safely below, near, and above the configured input budget. The in-budget request must return the exact offered choice IDs and usage within `configured_context - reserved_output_tokens`; the over-budget request must fail explicitly or be rejected by our verified preflight. Demonstrate that no successful over-budget response was silently truncated by comparing against the pinned model's exact prompt/token accounting.
- [x] Make the admission decision reusable and testable: use the verified exact d1 model tokenizer and prompt accounting path; never substitute a byte/character ratio. The runtime implementation and focused tests are Task 1. The measured policy admits at most `loaded_context_tokens - 1`; the server rejected an input equal to its 16,384-token context. If the pinned tokenizer, model digest, template or serving context differs, local admission must fail closed. Keep hosted Jev and scripted paths available.

**Task 0 ruling:** Move the fallback-routing check to Task 2, where the fallback coordinator exists. Requiring it here would make the pre-implementation gate circular; Task 2 already requires an unchanged packet and Jev byte-guard check. Spike evidence and reproduction scripts are in `Z:\_agent-scratch\survival-simulator\language-summary-spike\systemone-context-admission-report.md`.

**Gate:** Task 1 and the default-provider migration cannot proceed until the verified admission result satisfies ADR-0026. A failed or inconclusive spike is a no-go, not permission to rely on a server error or post-call token count.

### Task 1: Central provider catalog and local System One adapter

**Files:**
- Create: `world/provider_catalog.py`
- Create: `world/systemone_context.py`
- Modify: `world/decision.py`
- Modify: `requirements.txt`
- Test: `world/test_decision.py`

**Interfaces:**
- Consumes: `DecisionPacket`, `ChoiceAnswer`, existing `DecisionError`, and an injected asynchronous HTTPX transport.
- Produces: typed provider codes/catalog, `async SystemOneProvider.choose(packet) -> tuple[ChoiceAnswer, dict]`, and typed local readiness data used by Task 3.

- [x] Write transport-injected tests for exact System One request shape: `model`, the unchanged packet dump without `options` in `state`, and one named `choice` question whose criteria keys are the exact offered option IDs. Verify request ID and owner data stay scoped to that packet.
- [x] Prove the test fails before implementation because `provider_for("system_one")` is rejected. Use `python manage.py test world.test_decision` and retain the failing assertion as evidence during implementation, not as a committed test result.
- [x] Add `DecisionProviderCode`, `DecisionProviderDefinition`, `ProviderAttemptOutcome`, `ProviderUsage`, `ProviderWinner`, `ProviderAttempt`, `DecisionProviderEvidence`, and the single `DECISION_PROVIDER_CATALOG` in `world/provider_catalog.py`. Declare codes `scripted`, `system_one`, `jev`, labels, new-run default, fallback metadata, local choice bounds 2 and 26, the exact verified Ollama version/model digest/template hash, per-attempt timeout 10 seconds, local attempts 2, and the verified context/output-reserve policy from Task 0. Use those definitions rather than repeating provider IDs/limits in model/API/frontend configuration.
- [x] Factor Jev's existing state/question construction into one helper and make both Jev and System One consume it. Preserve the current rendered state and criteria exactly; the helper's output shape is:

```python
{
    "model": model,
    "state": packet.model_dump(mode="json", exclude={"options"}),
    "questions": {
        packet.request_id: {
            "type": "choice",
            "instructions": DECISION_INSTRUCTIONS,
            "criteria": criteria_by_option_id,
        },
    },
}
```

- [x] Add `SystemOneProvider` using the shared injectable HTTPX `AsyncClient` transport and configurable local base URL/model/timeout. Verify installed model digest, exact server version, System One template hash, and configured serving context before inference; an already-loaded model is not required because the serving context is verified through `/api/show`. Its request must remain cancellable by Task 2's whole-chain deadline. Parse the documented response (`answers[request_id].choice`, probabilities, confidence, `usage.input_tokens`, `usage.output_tokens`) into the existing `ChoiceAnswer` contract.
- [x] Validate response shape, returned model, exact request key, selected ID, exact probability keys, finite values in `[0, 1]`, and probability sum within the existing `0.01` tolerance. Reject option counts outside Ollama's documented local `choice` range of 2-26 with a typed `local_choice_limit` failure; do not remove or alter options.
- [x] Classify local HTTP transport, unsupported version/model, context refusal, and malformed response as named `DecisionError` cases. Error details are reduced to bounded static messages so packet content or credentials are not persisted.
- [x] Run `.venv/Scripts/python.exe manage.py test world.test_decision` and `manage.py check`; existing Jev packet and answer tests remain green. One real local d1 inference using the current typed packet succeeded with 4,321 app-predicted and Ollama-reported input tokens, zero output tokens, and an offered choice. Raw result remains in external scratch custody.
- [x] Pin `httpx==0.29.0` and `tokenizers==0.23.3` in `requirements.txt`. Add no tokenizer data to Git; use the verified local cache path and document the one-time download, SHA-256 check, pinned source revision, and LFM1.0 license/attribution in Task 5.

### Task 2: Bounded hosted fallback and durable provider attempts

**Files:**
- Modify: `world/decision.py`
- Modify: `world/services.py`
- Test: `world/test_decision.py`
- Test: `world/test_services.py`

**Interfaces:**
- Consumes: the provider catalog and `SystemOneProvider` from Task 1, existing `JevProvider`, persisted frozen request, claim-token transaction boundary, and `DECISION_CLAIM_LEASE`.
- Produces: `async SystemOneWithJevFallback.choose(packet)` and complete provider attempt evidence on both success and failure.

- [x] Add deterministic fake-transport tests that local unavailability, a context refusal, an invalid typed output after at most one retry, and an unsupported local option count lead to Jev fallback only for `system_one` mode. Prove `jev` direct and `scripted` modes never enter local fallback.
- [x] Convert the existing Jev HTTP call to the same injected asynchronous HTTPX transport so both local and hosted attempts can be cancelled by the single provider-chain deadline. Preserve its current request/validation contract and retry ceiling.
- [x] Run focused decision and service tests; initial fallback test failed with the expected assertion that System One context refusal was not routed to Jev.
- [x] Assert local and fallback receive the same request ID and byte-for-byte equivalent serialized frozen packet and option IDs; assert the fallback path checks the existing Jev 75,000-byte guard before calling Jev.
- [x] Add a negative test where the frozen request exceeds the Jev guard: local rejection is recorded, hosted transport is not called, no packet field is removed, and the typed failure evidence remains inspectable and retryable by the existing failed-request path.
- [x] Use the typed `DecisionProviderEvidence` contract from Task 1 with ordered provider code, model, outcome, elapsed milliseconds, error code and server-reported usage; store winning probabilities in the attempt, and the winning provider/model in `winner`. Include evidence on terminal `DecisionError` so `_resolve_one()` persists it with the failed status under the claim token. The persisted evidence shape is:

```python
class ProviderAttempt(TypedModel):
    provider: DecisionProviderCode
    model: str | None
    outcome: ProviderAttemptOutcome
    elapsed_ms: int
    error_code: str | None = None
    usage: ProviderUsage | None = None
    probabilities: dict[str, float]

class DecisionProviderEvidence(TypedModel):
    requested_provider: DecisionProviderCode
    attempts: list[ProviderAttempt]
    winner: ProviderWinner | None = None
```

  Serialize through `DecisionProviderEvidence.model_dump(mode="json")`.
- [x] Keep successful answer/evidence persistence atomic and claim-token guarded. Test local success, local failure plus hosted success, both providers failing, crash/retry using an already saved answer, and a stale claim token that cannot overwrite a newer owner.
- [x] Use `httpx.AsyncClient` under one `asyncio.timeout()` absolute 110-second deadline across both local attempts, hosted fallback attempts, and retry backoff. Per-operation connect/read timeouts alone are insufficient because a peer can continue sending data and exceed a claim lease. Set the decision claim lease to 180 seconds, leaving 70 seconds beyond the provider-chain deadline for persistence and scheduling; centralize both values and keep the lease projection/tests aligned.
- [x] Keep `_resolve_one()`'s existing synchronous service boundary by bridging the async provider coordinator with Django's `asgiref.sync.async_to_sync`; the coordinator owns one deadline around all attempts and fallback. Do not implement the deadline as a detached background thread that can continue network calls after the claim is released.
- [x] Translate expiry raised by `asyncio.timeout()` into a typed `DecisionError` such as `provider_deadline_exceeded`, carrying the ordered completed attempts and the timed-out attempt outcome. Persist this failed status and provider evidence atomically under the current claim token; do not leave the request `CLAIMED` until its lease expires or discard attempts from providers that already ran.
- [x] Prove slow local and hosted responses are cancelled at the absolute deadline, no later retry/fallback begins, no answer is applied, the request becomes visibly `FAILED` with ordered attempt evidence, and a new claim can retry it immediately without waiting for the 180-second lease. Also verify a crashed worker becomes reclaimable after the lease and the old claim token cannot persist a late answer after ownership changes.
- [x] Run `.venv/Scripts/python.exe manage.py test world.test_decision world.test_services world.test_staff_offers`; keep live provider calls out of the regular test path.

### Task 3: Provider readiness API and System One run default

**Files:**
- Modify: `world/provider_catalog.py`
- Modify: `world/models.py`
- Create migration under: `world/migrations/`
- Modify: `world/services.py`
- Modify: `world/views.py`
- Modify: `config/urls.py`
- Modify: `.env.example`
- Test: `world/test_api.py`
- Test: `world/test_services.py`

**Interfaces:**
- Consumes: typed provider catalog and readiness probe from Task 1, fallback adapter from Task 2.
- Produces: `GET /api/decision-providers/`, new-run default `system_one`, and run-specific resolution that does not change provider mid-run.

- [x] Add bounded readiness probing for Ollama `/api/version`, configured-model availability, and actual loaded context from `/api/ps` when present. Report the observed version, model, context length, and states `ready`, `unsupported_version`, `model_missing`, `unavailable`, or `not_loaded`. Use only the exact verified `0.40.21` profile; do not imply that another release works until its digest/template/context behavior is calibrated. Readiness must not download/load a model or call `/v1/systemone`.
- [x] Return provider codes, labels, default selection, readiness, fallback readiness and concise operator action through `GET /api/decision-providers/`; never return API-key values or an unbounded internal exception. Keep `/api/health/` focused on MySQL and migrations.
- [x] Run `python manage.py test world.test_api world.test_services`; the default-provider test must show that an omitted value resolves via System One while tests explicitly requesting scripted remain deterministic.
- [x] Change the shared provider catalog and `Run.provider` model choices/default to `system_one`, retaining `scripted` and direct `jev`. Add the migration required for Django model state. Do not change `CONTRACT_VERSION` or bootstrap ruleset identity because the frozen Jev packet and bootstrap are unchanged. The new-run response must persist the chosen provider, and no resolve request may override it.
- [x] Change `create_run()` and `POST /api/runs/` to default to catalog `system_one`; validate every value against the typed catalog. Update deterministic service/API fixtures to request `scripted` explicitly. Add one negative test proving an unknown provider is rejected and one test proving an omitted provider selects System One.
- [x] Route each public `/resolve/` and automatic play request through the provider stored on `Run`. Remove the `provider_name` override from `resolve_decisions(run)` and reject a `provider` property on the public resolve body with `provider_fixed_to_run`. Update tests to set the provider on run creation or patch the provider factory; do not preserve a second service-level routing path.
- [x] Configure `OLLAMA_BASE_URL` (default `http://127.0.0.1:11434`), `SYSTEM_ONE_MODEL` (default `d1:3b`), and the verified `SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS`/reserved-output policy through environment-backed settings. Read the actual loaded context from `/api/ps` when present, report unloaded context honestly, and flag expected/actual mismatch. Document setting the Ollama server's `OLLAMA_CONTEXT_LENGTH` to the same expected value. Enforce Task 0's verified admission policy before applying a local result; do not assume server-side rejection or post-call usage alone provides admission. Persist server-reported usage after successful calls.
- [x] Confirm whether `makemigrations --check --dry-run` is clean after adding the migration and apply it before using the UI, per the local-simulation runbook.

### Task 4: Run-accurate provider controls and attempt inspection

**Files:**
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/index.css`
- Modify: `world/services.py`
- Test: `world/test_api.py`

**Interfaces:**
- Consumes: provider catalog/readiness API from Task 3 and decision provider evidence from Task 2.
- Produces: a new-run provider selector, current-run provider label and person-scoped provider/attempt inspection.

- [x] Load the typed choices/readiness once from `/api/decision-providers/`; default new-run selection from the returned catalog, not a second JS provider-ID list. Show local readiness, configured model/context, and whether hosted fallback is configured. When local is unavailable but fallback is ready, make that automatic fallback explicit before creating the run. The local readiness card displays the verified model/context; `not_loaded` is treated as load-on-first-decision, not unavailable.
- [x] Make the selector label explicitly apply to new runs only. Do not send it to `/resolve/`; show the persisted run provider in selected-run details. In the live UI, switched the next-run selector from System One to scripted while Run 173 remained labelled System One, then restored the selector to System One.
- [x] Show each person's winning provider/model, fallback attempts and server-reported usage while keeping provider packet privacy. Live Run 173's Anthony Jenkins detail showed local `choice_limit`, then hosted Jev `answered` (12,970 input / 61 output tokens, 577ms).
- [x] Add API assertions for readiness fields, absence of secrets, public per-call override rejection, persisted run-provider labels, and success/failure attempt evidence projection. Verify saved answers remain reusable without a new provider request. Focused test command passed 111 tests.
- [x] In the live React UI, verify local System One result/evidence and real hosted fallback from Run 173; verify changing the next-run selector does not change the existing run provider.
- [x] Run frontend lint/build and focused API tests; manually inspect a scripted run previously, local System One run 173, and an actual fallback in the UI. Browser console had no errors or warnings on the local-provider verification.

### Task 5: Operational guidance, ADR precision and bounded live acceptance

**Files:**
- Modify: `.env.example`
- Modify: `.agents/runbooks/local-simulation-schema-and-runs.md`
- Modify: `docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md`
- Modify: `docs/decisions/README.md` only if the existing entry needs a corrected summary
- Modify: `docs/v2/feature-map.md`
- Modify: `docs/v2/roadmap.md`
- Test/verify: focused backend checks, migration checks, frontend lint/build, local provider, and one bounded real-provider wave

**Interfaces:**
- Consumes: completed provider, readiness, persistence and UI tasks.
- Produces: a supported setup/readiness/runbook contract, evidence-based feature-map row, and 7a.2 closeout.

- [x] Document the tested Ollama/model/context setup, `OLLAMA_BASE_URL`, provider readiness, tokenizer download/checksum, hosted fallback and the difference between database health and provider readiness in the local operations runbook. `.env.example` points to the runbook. Application restarts follow the existing local-app procedure; no secrets are printed.
- [x] Update ADR-0026 with fail-closed exact prompt admission, reserved output, run-persisted provider choice and operator readiness. Cite the [System One API docs](https://github.com/ollama/ollama/blob/v0.40.21/docs/capabilities/decision.mdx), [pinned 0.40.21 handler](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go), and tokenizer revision. The prior exact prompt/tokenizer/context spike proves the implemented admission contract; no admission is inferred from byte limits or post-call usage.
- [x] Record safe host posture: local Ollama defaults to loopback; provider readiness does not disclose the configured base URL or credentials. Non-loopback configuration remains an explicit operator change.
- [x] Applied migration `0027_default_system_one_provider`, confirmed `/api/health/` reports current schema, and ran fresh 100-person Run 173 with actual local d1. It froze 85 initial decisions (the seeded bootstrap count varies); all 85 were applied once and started activities in 151.6s. System One won 73; 12 27-plus-choice packets used the same frozen packet with hosted Jev fallback. Successful local input usage was 6,638-14,102 tokens (median 11,568); maximum observed was below the 16,384-token admitted context. Do not assume a fixed 90-decision wave. This is initial-wave acceptance only; full-day/overnight belongs to Stage 8b.
- [x] Run 173 naturally exercised 12 local choice-limit fallbacks. A live person detail showed the ordered local rejection and Jev success, including Jev usage; the persisted packet and exact-byte same-packet fallback are covered by provider tests. Did not rewrite a frozen packet to manufacture a context-limit scenario; local context refusal and fallback remain covered by automated tests.
- [x] Kept provider/run evidence out of Git; recorded aggregate acceptance evidence in `Z:\_agent-scratch\survival-simulator\system-one-run-173-summary.json`. Updated ADR, feature map and roadmap from the observed count and provider outcomes.
- [x] Focused backend tests passed (111 tests): `world.test_provider_selection`, `world.test_decision`, `world.test_services`, and `world.test_api`; `manage.py check`, `makemigrations --check --dry-run`, frontend lint and build passed. Long full-day/overnight acceptance remains outside this stage and outside the regular test path.
- [x] Obtain fresh exact-head independent Luna review for `881147017995e6cd83466a0244c1942a4c0c8a3b`; no actionable findings. Merge PR #75 to `codex/version-2-simpy` at `00563f4ac00697ffb07c0b538641b3040646e896`, then fast-forward the v2 checkout to that commit before planning 7a.2a.

## Exit Conditions

Stage 7a.2 closes when Task 0 proves safe pinned-model context admission, non-truncation and output reservation; new runs default to the typed local System One route; scripted and direct Jev remain explicit options; local availability/version/model/context and fallback readiness are visible; local responses pass the existing frozen-choice contract; deterministic local failure classes use the same unchanged packet for bounded hosted fallback; over-75-KB Jev fallback fails visibly without request mutation; provider-chain cancellation is bounded to 110 seconds under a 180-second claim lease, with deadline expiry stored as a typed failed decision and immediately retryable; attempts/winner survive storage and answer reuse; provider choice cannot drift after run creation; setup, migration, UI and evidence documentation agree; the 100-person local initial wave has a truthful bounded outcome report; focused checks pass; and the exact-head review is green. If Task 0 cannot prove the admission contract, the provider implementation is not enabled and Stage 7a.2 requires a separately reviewed ADR/roadmap amendment. This stage does not claim provider quality equivalence, sustained full-day local throughput, or exactly-once provider delivery.
