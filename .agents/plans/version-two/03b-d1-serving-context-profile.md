# Stage 3 d1 serving-context profile follow-up

> **Status:** The refreshed maintenance procedure and source scope passed exact-head review and merged in PR #131 at `main@34dcf6b0c1028b03daa5d85e8a9b658f30f0f9f6`; the context-boundary fixture extension was included in that reviewed plan. Profile source integration passed exact-head independent review and merged in PR #143 at `main@19583942d4ae8dc704213c266b58c0ccd1c7565c`. The exclusive lease is released. Stage 3 refreshed its route-baseline JIT to current `main@9ee4e47479cd5fc1fbffb0688388e906c141d579` after Stage 2 PRs #146/#147 and Stage 7 PR #148; that JIT awaits fresh exact-head review. No inference is authorized until the refreshed route-baseline JIT and each caller's own JIT pass their post-merge review gates.

**Goal:** Make the unchanged Stage 3 decision that was rejected at 16,620 estimated input tokens fit the exact pinned d1 serving profile, then return to the unforced route-baseline JIT. Preserve the System One request, state, criteria, evidence, option set, order, and simulation mechanics.

**Original planning snapshot:** `main@06c0317bb3e2ad7c69331c352188640fdbeb799d`, later refreshed through the isolated Stage 3 branch. Stage 1 PR #134 merged schedule/observation source; PRs #135, #136, #138, #139 and #140 updated Stage 1 JIT/roadmap documents. Stage 2 PR #137 updated its JIT only. Stage 7 PR #141 adds offline decision-loop tooling/docs and PR #142 updates roadmap/feature-map status. Profile integration PR #143 merged at `main@19583942d4ae8dc704213c266b58c0ccd1c7565c`. Current `main@9ee4e47479cd5fc1fbffb0688388e906c141d579` includes Stage 2 PR #146 offer expiry and PR #147 status closeout, plus Stage 7 PR #148 read-only recorded-event playback. Those later changes do not alter Stage 3 provider/profile interfaces or the existing event-pagination contract. Stage 3 will coordinate before editing the shared feature-map provider row.

## Evidence and verified boundary

- The preserved Run 1 decision was rejected locally before any System One submission: the pinned client tokenizer estimated 16,620 input tokens plus one reserved token against a 16,384-token serving profile, exceeding it by 237. Its failed packet has no Ollama usage measurement. Run 1 remains immutable and cannot be retried or resolved.
- Read-only `GET /api/version`, `/api/ps`, `/api/tags`, and `POST /api/show` metadata calls to both `127.0.0.1:11537` and `127.0.0.1:11434` at 2026-12-13 16:43-16:44 UTC found Ollama `0.40.21`, no resident model on either endpoint, and the same installed `d1:3b` digest `8c2d9ddae4413c38b183644320b6f4bca4c5f629ae9e5104c3b13a150ed85e7e`. Its metadata advertises `lfm2.context_length=32768`, while its Modelfile parameters set `num_ctx=16384`. RTX 3060 memory was 688/12288 MiB used at the snapshot. This is an inventory snapshot only; the GPU and endpoints may have changed.
- The SHA256 of the exact `model_info["tokenizer.chat_template.systemone"]` from `/api/show` was `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e` on both endpoints; this is the field the app verifies. The tokenizer SHA remains `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`. The separate top-level display template is not the System One template. The reported architecture ceiling does not override the configured serving context.
- Ollama `v0.40.21` `SystemOneHandler` schedules a runner with no per-request options; its model-options function applies model defaults, and `usesAutomaticNumCtx` returns false when the model has an explicit `num_ctx`. Therefore changing only `OLLAMA_CONTEXT_LENGTH` cannot override this model's explicit `num_ctx=16384`. See the pinned [`SystemOneHandler` and model-options code](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go#L2384-L2427) and [`usesAutomaticNumCtx`](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go#L2491-L2511).
- Ollama 0.40.21's `/api/create` request accepts a `model`, `from`, and `parameters` map; the `CreateRequest` has no `modelfile` field. Use the pinned [`CreateRequest` fields](https://github.com/ollama/ollama/blob/v0.40.21/api/types.go#L3494-L3552) and [`CreateHandler`](https://github.com/ollama/ollama/blob/v0.40.21/server/create.go#L2278-L2379), not examples that may target a newer release.
- Ollama's current official d1 page confirms this is a decision model using typed `/v1/systemone` scoring and reports the same digest and `num_ctx=16384`; this is corroboration, while the exact local metadata above governs the installed artifact. The page states d1 is not a chat/generation model: [Ollama d1:3b](https://ollama.com/library/d1:3b).
- No inference, model load, model creation, server setting change, Run 1/API/database access, or Stage 3 source change occurred during these checks. Stage 1 cleared these read-only metadata calls and reports no active provider caller; its dinner-study JIT remains pinned to the old profile and must be paused/refreshed/reviewed before inference if the profile on `main` changes. Stage 2 reports no provider use planned through the Stage 3 run, and Stage 7's active work is provider-free.

**Execution result (2026-12-13 17:19 UTC):** The reviewed `/api/create` body was sent once to `127.0.0.1:11537` and returned `success`. Alias `d1:3b-v2-32768` now has digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`, `num_ctx=32768`, architecture ceiling 32768, capabilities `decision,vision`, and the unchanged System One template SHA256 `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e`. The original `d1:3b` tag remains digest `8c2d9ddae4413c38b183644320b6f4bca4c5f629ae9e5104c3b13a150ed85e7e` with `num_ctx=16384`. Both `/api/ps` lists are empty. The alias is visible with the same digest on both endpoints because both `/api/show` responses return the same two absolute blob paths; read-only `Get-Item` and `fsutil file queryFileID` confirmed those paths resolve to the same backing files on this host. No `/api/create` call was sent to `11434`. At the 17:19 snapshot, the exclusive lease remained held pending review; after exact review passed at `2bd2cc6069f3ac61b8f4b66bbce93654b90035d6`, the lease was released at 17:22 UTC. Future System One calls remain canonicalized to `11537`; do not load or use the alias until source integration and each caller's JIT are refreshed and reviewed. No source change, inference, or Run 1/API/database access occurred.

**Shared-interface coordination:** A `d1:3b`-derived model with a larger `num_ctx` has a new digest. The Stage 3 app verifies an exact model/profile pair, and concurrent reviewed sessions may share one resident model at one coordinated endpoint. Current main `9ee4e474` includes Stage 3 profile PR #143, Stage 2 PRs #146/#147 and Stage 7 PR #148; these do not change Qwen notice generation/interpretation or the event-pagination contract. Stage 1 must refresh and independently review its dinner JIT against the merged profile before provider use. PR #139 requires Stage 1 to pin and preflight Qwen notice generation/interpretation through `OLLAMA_BASE_URL` and the separate hosted fallback; it does not pin a Qwen profile. The Stage 3 route JIT must determine whether natural notice calls occur and pin/preflight Qwen separately if so. Stage 2 reports no current provider use; Stage 7's current work remains frontend-only/provider-free. Across sessions, permit at most one provider-triggering request in flight per session; do not add a global request lock or unload/restart the shared server. Keep System One calls canonicalized to `11537`, the designated endpoint; both Ollama APIs expose one shared alias backing store, not separate copies.

## Scope

Included:

- Keep the published `d1:3b` artifact and its 16,384-token setting unchanged.
- After the coordination gates below, create one named derived profile (`d1:3b-v2-32768`) from the installed model with `PARAMETER num_ctx 32768` on the coordinated shared endpoint `11537`. Record its resulting digest exactly before source integration.
- Update the application's single default verified profile to that alias, exact resulting digest, exact System One template, pinned tokenizer, and serving context `32768`; update the documented default configuration accordingly. This is profile metadata only; it must not change any model-visible request content. Keep the published `d1:3b` artifact and its manifest unchanged.
- Refresh and re-review the route-baseline JIT after the profile source change, then start a new isolated unforced baseline under the standard run API.

Excluded:

- Any generic `/api/generate`, `/api/chat`, `ollama run`, warm-up, or synthetic inference call. d1 only receives actual typed System One decisions through the reviewed simulation path.
- Any mutation, retry, resume, SQL aggregation, or cleanup of Run 1 or its database/API.
- Prompt compaction, altered tokenizer estimates, reduced history/evidence/options, forced choices, seeded route edits, or changed simulation rules.
- Global Ollama environment changes, server restart, unload, deleting/replacing the original model, or use of a second endpoint/model copy.
- Board-exposure or notice-treatment changes; route opportunity remains distinct from notice exposure, attention, belief, and action.

## Tasks and gates

### 1. Confirm the shared profile contract

1. Record Session 1's coordination: PR #134 has no provider-catalog conflict; its current dinner-study JIT pins the old profile and must be paused, then refreshed and independently reviewed against the profile on `main` before inference. Session 1 agrees not to run that study during profile maintenance. Confirm there is no provider request or profile maintenance active or imminent across Sessions 1, 2 and 7.
2. Confirm Stage 2 remains provider-free through the Stage 3 run and Stage 7 remains provider-free while its offline study continues. Inspect current branch heads for `world/provider_catalog.py`, context verification, or endpoint configuration. PR #134 is merged and has no provider-catalog conflict. Refresh Stage 3 from current `main` again before source edits.
3. Do not let any session use the old model profile after the new profile is merged. Any session seeking provider use must refresh and independently review its JIT against the current profile and endpoint first. If an owner cannot pause or refresh before its next call, stop profile maintenance and Stage 3 inference until sequencing is resolved.
4. Refresh the coordination card and resource ledger with the agreed sequence, exact branch/head, and no-lease status.

**Exit:** all other sessions have confirmed a provider-free interval through the Stage 3 baseline and commit to refreshing/reviewing their JIT before later provider use, or the work stops without changing endpoint state.

### 2. Review the exact model-profile maintenance procedure

- Obtain fresh independent exact-head review of this JIT. The review must verify that `num_ctx=32768` is within the installed digest's advertised 32,768 architecture ceiling, that the original tag remains unchanged, that the derived alias is the only candidate, that endpoint/profile sharing is explicit, and that the rollback does not remove another session's model.
- Review and record the exact alias name, `/api/create` JSON fields and values, endpoint, current inventory and owner before any mutating call. No token or prompt content belongs in the JIT or shared card.
- If any exact profile detail differs from the read-only snapshot, refresh this plan and obtain a fresh exact review before proceeding.

### 3. Create the derived profile under an exclusive maintenance lease

**Exclusive resource:** Ollama model/profile inventory and runner configuration on `127.0.0.1:11537`. Acquire only after an immediate fresh check confirms no active or imminent caller on either session and the resource ledger grants the exclusive maintenance interval. Ordinary inference is stopped for all sessions during this interval. Stage 1's dinner-study JIT remains paused until refreshed/reviewed for the merged profile.

1. Recheck both endpoints' version, `/api/ps`, installed digest, and the shared-model caller status. Confirm the original tag still has the expected digest and `num_ctx=16384`, and confirm `d1:3b-v2-32768` is absent from `/api/tags`. If the alias exists, stop without overwriting it.
2. Use Ollama 0.40.21 `/api/create` on `11537` with the exact JSON body `{"model":"d1:3b-v2-32768","from":"d1:3b","parameters":{"num_ctx":32768},"stream":false}`. Do not send a `modelfile` field, restart Ollama, change its environment, load the model, or touch `11434`.
3. Use read-only `/api/show`, `/api/tags`, and `/api/ps` to record the alias's exact digest, base model, context parameter, model architecture ceiling, System One template hash, and unloaded state. Verify the original model digest and parameter remain unchanged and the new alias is not resident.
4. If any verification fails, preserve the original model, record the failure, and stop. Delete only the newly created alias if and only if the exact alias is unused, no request is in flight, and a fresh exclusive maintenance lease authorizes rollback.
5. Release the lease only after alias metadata verification and the original profile check; notify every active session. The alias remains unloaded until an approved simulation call needs it.

### 4. Integrate exact profile metadata in source

**Files:** `config/settings.py`, `world/decision.py`, `world/provider_readiness.py`, `world/provider_catalog.py`, `world/provider_diagnostics.py`, `world/systemone_context.py`, `.env.example`, existing exact-profile/context-boundary and endpoint-routing behavior coverage in `world/test_decision.py`, `world/test_provider_selection.py` and `world/test_communication.py`, `docs/v2/feature-map.md`, `.agents/runbooks/local-simulation-schema-and-runs.md`, and the refreshed Stage 3 route JIT.

- Replace the single default verified profile with the discovered alias name and digest, System One template hash, tokenizer SHA, server version, 32,768 context and one-token output reserve. In `world/provider_diagnostics.py`, allowlist the new alias while retaining `d1:3b` for historical records. Update `.env.example` model/context values and explain that the alias itself pins `num_ctx=32768`. Keep generic `OLLAMA_BASE_URL` unchanged for Qwen notice generation, and add a dedicated `SYSTEM_ONE_OLLAMA_BASE_URL` setting defaulting to canonical `http://127.0.0.1:11537`; point SystemOneProvider and its readiness probe at this setting. `config/settings.py` currently derives System One model/context defaults from the verified profile; retain that behavior. The Stage 3 run JIT must verify the two endpoint paths separately and cover any natural notice-generation call; this source slice does not change notice model, prompt, request shape or server configuration.
- Update the `world/systemone_context.py` module description to refer to the verified local d1 profile rather than naming the old tag. Do not change tokenization or admission logic.
- Refresh existing exact-profile/context-boundary fixtures in `world/test_decision.py` and `world/test_provider_selection.py` to name the new default identity/context and preserve the reserve-aware limit at 32,767 usable input tokens. Add behavior assertions proving the decision request and readiness probe use `SYSTEM_ONE_OLLAMA_BASE_URL`, and the existing local Qwen request remains routed through generic `OLLAMA_BASE_URL`. Keep proposal/request rendering fixtures that intentionally exercise explicit model arguments unchanged. The new routing checks must fail under mutations that restore either System One call site to the generic setting; capture that failure before restoring code.
- Keep the request renderer, estimator algorithm, JSON formatting, state fields, evidence and options byte-for-byte unchanged. The model-visible request differs only by the verified serving-profile identity/context; the separately scoped endpoint setting changes transport routing only.
- Before source edits, add the exact alias metadata to this JIT and obtain a fresh exact-head review for the revised plan. Stage 3 owns the `world/provider_catalog.py` change; Session 1 confirmed it has no edit there. Refresh the Stage 1 JIT after the source PR merges and before Stage 1 inference.
- Post-maintenance follow-up: the source integration also updates `docs/v2/feature-map.md` to record the verified alias while retaining the original profile as historical evidence, and `.agents/runbooks/local-simulation-schema-and-runs.md` to document current setup. These documentation edits do not alter the maintenance action or authorize inference.
- Do not add a test that only checks catalog constants or code shape. The source JIT must add behavior assertions for the System One request and readiness endpoint split while preserving the existing Qwen generic endpoint, and must show those assertions fail when either System One caller is mutated back to the generic setting. Existing exact-profile and admission-boundary coverage must remain behavior-based.
- Publish a focused draft PR. Merge only after exact-head independent review and required checks are green; fast-forward from the merged main before any run.

### 5. Resume the route baseline under a refreshed JIT

- Update `.agents/plans/version-two/03a-route-baseline-context-fit.md` against the merged profile SHA and verified model digest/context. Obtain fresh exact review before any new run.
- Use a new isolated worktree, database, API and metadata-only controller. Run 1 stays preserved and untouched.
- Use the agreed shared endpoint and exact alias. The first actual `/v1/systemone` call must be a standard frozen simulation decision; do not issue a preload or verification inference.
- At the immediate preflight, on `11537` accept either the exact alias resident at 32,768 or no resident d1 model, and require no d1 runner on `11434`. If the exact alias is resident only on `11537`, share it after confirming no conflicting maintenance and one outstanding Stage 3 provider-triggering request maximum. If d1 is not resident on either endpoint, record one temporary initial-load owner for the first normal run resolve. If any d1 runner is resident on `11434` (even if also on `11537`), or another model/profile is resident on `11537`, stop and coordinate rather than loading a second copy or switching endpoint. Check Qwen separately on `11434` when natural notice work can occur, including its GPU impact. After any initial resolve that loads d1 settles, verify `/api/ps` shows the exact alias/digest at 32,768 only on `11537`, inspect GPU headroom and processor placement, then release temporary load ownership and notify the other sessions. Never unload or change server settings.
- Stop and preserve the new run if context accounting, profile identity, provider readiness, resource status, or model placement differs from the reviewed plan. Never retry an uncertain resolve.
- Apply the existing 64800..151200 route gate and only run route aggregates after the full interval settles. Preserve the one-seed and route/notice limitations in the report.

## Rollback and resource fences

- Original `d1:3b` manifest, endpoint configuration, and server process are immutable throughout.
- Alias deletion requires a separate immediate maintenance check and lease, proof that no active session depends on it, and exact name/digest matching. Never use broad delete or unload commands.
- Keep Stage 1, Stage 2 and Stage 7 worktrees, databases and runs untouched. The only shared resource this plan may change is one named d1 alias on 11537 during a reviewed exclusive maintenance lease.
- No database migration is included. The Stage 3 run uses fresh current-main migrations only after its own JIT gate.

## Review focus

- Does pinned source prove why an explicit Modelfile `num_ctx` defeats environment-only configuration for System One?
- Does exact installed metadata support 32,768 without mistaking an upstream library page or tag for the installed digest?
- Are shared alias adoption, `provider_catalog.py` ownership, the single-resident model rule and the exclusive maintenance lease all explicit?
- Does the `/api/create` body match Ollama 0.40.21's `CreateRequest` fields, preserve the original model, reject an existing alias, and restrict mutation/rollback to one deterministic alias?
- Are exact resulting alias metadata and a source-level profile verification planned before inference?
- Does the eventual run use only its first normal System One decision as the load path, with no generate/chat/warm-up call?
- Are Run 1, session resources, frozen packet, personal evidence, replay and route/notice distinctions protected?
