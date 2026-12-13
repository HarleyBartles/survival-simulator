# Stage 3 d1 serving-context profile follow-up

> **Status:** proposal for exact-head review. This plan identifies the next bounded Stage 3 slice; it is not an inference lease, model-maintenance authorization, or permission to change a shared endpoint.

**Goal:** Make the unchanged Stage 3 decision that was rejected at 16,620 estimated input tokens fit the exact pinned d1 serving profile, then return to the unforced route-baseline JIT. Preserve the System One request, state, criteria, evidence, option set, order, and simulation mechanics.

**Planning base:** current `main@3e37be51b74d11131f2eb020ef6433aa9f41bbaa`, refreshed into the isolated Stage 3 branch. PR #133 changed Stage 2 planning documents only.

## Evidence and verified boundary

- The preserved Run 1 decision was rejected locally before any System One submission: the pinned client tokenizer estimated 16,620 input tokens plus one reserved token against a 16,384-token serving profile, exceeding it by 237. Its failed packet has no Ollama usage measurement. Run 1 remains immutable and cannot be retried or resolved.
- Read-only `GET /api/version`, `/api/ps`, `/api/tags`, and `POST /api/show` metadata calls to both `127.0.0.1:11537` and `127.0.0.1:11434` at 2026-12-13 16:43-16:44 UTC found Ollama `0.40.21`, no resident model on either endpoint, and the same installed `d1:3b` digest `8c2d9ddae4413c38b183644320b6f4bca4c5f629ae9e5104c3b13a150ed85e7e`. Its metadata advertises `lfm2.context_length=32768`, while its Modelfile parameters set `num_ctx=16384`. RTX 3060 memory was 688/12288 MiB used at the snapshot. This is an inventory snapshot only; the GPU and endpoints may have changed.
- The SHA256 of the exact `model_info["tokenizer.chat_template.systemone"]` from `/api/show` was `b47201d762e02dcc447fe22f76d7375deb341d3f52714f2689b4c70e1de67a7e` on both endpoints; this is the field the app verifies. The tokenizer SHA remains `8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee`. The separate top-level display template is not the System One template. The reported architecture ceiling does not override the configured serving context.
- Ollama `v0.40.21` `SystemOneHandler` schedules a runner with no per-request options; its model-options function applies model defaults, and `usesAutomaticNumCtx` returns false when the model has an explicit `num_ctx`. Therefore changing only `OLLAMA_CONTEXT_LENGTH` cannot override this model's explicit `num_ctx=16384`. See the pinned [`SystemOneHandler` and model-options code](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go#L2384-L2427) and [`usesAutomaticNumCtx`](https://github.com/ollama/ollama/blob/v0.40.21/server/routes.go#L2491-L2511).
- Ollama's current official d1 page confirms this is a decision model using typed `/v1/systemone` scoring and reports the same digest and `num_ctx=16384`; this is corroboration, while the exact local metadata above governs the installed artifact. The page states d1 is not a chat/generation model: [Ollama d1:3b](https://ollama.com/library/d1:3b).
- No inference, model load, model creation, server setting change, Run 1/API/database access, or Stage 3 source change occurred during these checks. Stage 1 reports no active or planned provider call and cleared these read-only GETs. Stage 2 and Stage 7 also report no active model call or maintenance.

**Shared-interface blocker:** A `d1:3b`-derived model with a larger `num_ctx` has a new digest. The Stage 3 app currently verifies an exact model/profile pair, and all concurrent sessions are expected to share one resident model at one coordinated endpoint. Do not create or use a derived alias until Session 1 (Stage 1) agrees on the common model name/profile and the active-session code ownership/merge order for `world/provider_catalog.py` is clear. Do not load a second copy on `11434` as a workaround.

## Scope

Included:

- Keep the published `d1:3b` artifact and its 16,384-token setting unchanged.
- If all active sessions agree, create one named derived profile (`d1:3b-v2-32768`) from the installed model with `PARAMETER num_ctx 32768` on the coordinated shared endpoint `11537`. The resulting digest must be recorded exactly before source integration.
- Update the application profile allowlist to verify the alias, exact resulting digest, exact System One template, pinned tokenizer, and serving context `32768`. This is profile metadata only; it must not change any model-visible request content.
- Refresh and re-review the route-baseline JIT after the profile source change, then start a new isolated unforced baseline under the standard run API.

Excluded:

- Any generic `/api/generate`, `/api/chat`, `ollama run`, warm-up, or synthetic inference call. d1 only receives actual typed System One decisions through the reviewed simulation path.
- Any mutation, retry, resume, SQL aggregation, or cleanup of Run 1 or its database/API.
- Prompt compaction, altered tokenizer estimates, reduced history/evidence/options, forced choices, seeded route edits, or changed simulation rules.
- Global Ollama environment changes, server restart, unload, deleting/replacing the original model, or use of a second endpoint/model copy.
- Board-exposure or notice-treatment changes; route opportunity remains distinct from notice exposure, attention, belief, and action.

## Tasks and gates

### 1. Confirm the shared profile contract

1. Obtain written coordination from Session 1 that a single common 32,768-context alias is acceptable for active d1 sessions after the exact code profile is merged. Confirm no provider request or profile maintenance is active or imminent across Sessions 1, 2 and 7.
2. Inspect their current branch heads and pending changes for `world/provider_catalog.py`, context verification, or endpoint configuration. Agree one merge order. If Session 1 requires the current `d1:3b` name/digest/profile, stop here; Stage 3 remains blocked rather than creating a parallel resident model.
3. Refresh the coordination card and resource ledger with this proposal, shared-profile decision, branch/head, and no-lease status.

**Exit:** shared alias/profile and source ownership are agreed, or the work stops without changing endpoint state.

### 2. Review the exact model-profile maintenance procedure

- Obtain fresh independent exact-head review of this JIT. The review must verify that `num_ctx=32768` is within the installed digest's advertised 32,768 architecture ceiling, that the original tag remains unchanged, that the derived alias is the only candidate, that endpoint/profile sharing is explicit, and that the rollback does not remove another session's model.
- Review and record the exact alias name, Modelfile, endpoint, current inventory and owner before any `/api/create` call. No token or prompt content belongs in the JIT or shared card.
- If any exact profile detail differs from the read-only snapshot, refresh this plan and obtain a fresh exact review before proceeding.

### 3. Create the derived profile under an exclusive maintenance lease

**Exclusive resource:** Ollama model/profile inventory and runner configuration on `127.0.0.1:11537`. Acquire only after an immediate fresh check confirms no active or imminent caller on either session and the resource ledger grants the exclusive maintenance interval. Ordinary inference is stopped for all sessions during this interval.

1. Recheck both endpoints' version, `/api/ps`, installed digest, and the shared-model caller status. Confirm the original tag still has the expected digest and `num_ctx=16384`.
2. Use Ollama's create-model API on `11537` with `name=d1:3b-v2-32768` and a Modelfile containing exactly `FROM d1:3b` plus `PARAMETER num_ctx 32768`. Do not restart Ollama, change its environment, load the model, or touch `11434`.
3. Use read-only `/api/show` and `/api/tags` to record the alias's exact digest, parent/base digest, context parameter, model architecture ceiling and System One template hash. Verify the original model digest and parameter remain unchanged.
4. If any verification fails, preserve the original model, record the failure, and stop. Delete only the newly created alias if and only if the exact alias is unused, no request is in flight, and a fresh exclusive maintenance lease authorizes rollback.
5. Release the lease only after alias metadata verification and the original profile check; notify every active session. The alias remains unloaded until an approved simulation call needs it.

### 4. Integrate exact profile metadata in source

**Files:** `world/provider_catalog.py`, `world/systemone_context.py` if its profile constants require a distinct named profile, and the existing decision-context coverage only where a real contract gap exists.

- Pin the discovered alias name and digest, System One template hash, tokenizer SHA, server version, 32,768 context and one-token output reserve as one verified profile.
- Keep the request renderer, estimator algorithm, JSON formatting, state fields, evidence and options byte-for-byte unchanged. The only difference is the serving-profile identity and context value.
- Before source edits, add the exact alias metadata to this JIT and obtain a fresh exact-head review for the revised plan. Respect the agreed `world/provider_catalog.py` merge owner.
- Do not add a test that only checks catalog constants or code shape. If no existing behavior test exercises rejection of an unsupported model/profile or admission of the exact boundary, identify that actual gap and define a falsifiable test plan in the review. Tests are outside this JIT unless separately authorized.
- Publish a focused draft PR. Merge only after exact-head independent review and required checks are green; fast-forward from the merged main before any run.

### 5. Resume the route baseline under a refreshed JIT

- Update `.agents/plans/version-two/03a-route-baseline-context-fit.md` against the merged profile SHA and verified model digest/context. Obtain fresh exact review before any new run.
- Use a new isolated worktree, database, API and metadata-only controller. Run 1 stays preserved and untouched.
- Use the agreed shared endpoint and exact alias. The first actual `/v1/systemone` call must be a standard frozen simulation decision; do not issue a preload or verification inference.
- Because the new profile is not resident, coordinate one temporary load owner for the first actual run resolve. After it settles, verify `/api/ps` shows the exact alias/digest with a 32,768 context, inspect GPU headroom and processor placement, then release temporary load ownership and notify the other sessions. Do not unload the model.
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
- Does creation preserve the original model and restrict mutation/rollback to one deterministic alias?
- Are exact resulting alias metadata and a source-level profile verification planned before inference?
- Does the eventual run use only its first normal System One decision as the load path, with no generate/chat/warm-up call?
- Are Run 1, session resources, frozen packet, personal evidence, replay and route/notice distinctions protected?
