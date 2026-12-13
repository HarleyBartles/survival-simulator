# Stage 3 d1 context accounting and route-baseline follow-up

> **For agentic workers:** use the `manual` lane after exact plan review. This follow-up plan follows the preserved incomplete Stage 3 route-baseline run; it does not resume or alter that run.

**Goal:** Establish why the Stage 3 run's local context admission check rejected one frozen decision, correct the check only if its estimate can be grounded in the exact d1 request/render path, then repeat the unforced Stage 3 full-day route baseline on current `main`.

**Current evidence:** Run 1 in `survival_simulator_wt_48d80f6832b759d5` stopped at sim65032 with one failed and three pending decisions. One frozen decision had 11 options and the client-side tokenizer estimated 16,620 tokens against a 16,384-token context with a one-token reserve. The app raised `local_context_limit` before submitting to Ollama. The same client estimator is checked against Ollama's `input_tokens` on every successful System One response; 153 answers passed that check, but the failed packet has no endpoint usage count because it was never submitted. An offline estimate of 12,659 tokens after compacting state JSON was also client-side only and is not evidence of endpoint fit. One earlier empty-prompt `/api/generate` preload attempt was rejected with `d1:3b does not support generate`; it returned no text and `/api/ps` remained empty. That setup attempt was a mistake. The later run used Ollama 0.40.21's `/v1/systemone` typed choice/yes-no/score path, distinct from generic `/api/generate` and `/api/chat`; the d1 encoder passes structured state/questions to a native decision scorer. The Jev fallback attempt failed credential validation before hosted request creation; `fallback_ready=false`, so there was no hosted request.

**Source and behavior boundary:** This historical JIT was based on `main@7b70077e56ee4f9f1be113b4dfca60318297fb9b`; its Run 1 source remains immutable at `7c3278dc0d7f3cfb01399ee7764eb269455562da`. PR #129 adds `GET /api/runs/{run_id}/events/` with bounded `limit`/`before_sequence` pagination; use it for bounded controller telemetry on the next run. The exact route aggregates still come from a reviewed run-scoped database query. The active Stage 3 planning branch has since refreshed through `main@8e9e689f4441b2e3cadd023ce93197e4d8e95559` (Stage 1 PRs #134, #135, #136, #138, #139 and #140; these later PRs contain JIT/roadmap updates without provider-catalog changes).

**Follow-up result (2026-12-13):** Later exact model metadata shows the installed d1 digest advertises a 32,768-token architecture context but its model parameters explicitly fix serving `num_ctx=16384`. Pinned Ollama 0.40.21 System One schedules the runner without request options and preserves explicit model `num_ctx`, so changing only `OLLAMA_CONTEXT_LENGTH` is insufficient. Both endpoints were empty during the 16:43-16:44 UTC read-only snapshot. A derived alias would have a new digest and change the shared provider-profile contract. The conditional [03b context-profile JIT](03b-d1-serving-context-profile.md) now governs any such profile change; it requires active-session agreement, exact review and an exclusive maintenance lease. This does not authorize the maintenance or clear the run gate.

**Candidate change:** No prompt compaction or estimator change is approved. The pinned Ollama 0.40.21 `SystemOneHandler`, model-options path, d1 encoder, native runner, exact model template and pinned tokenizer have been inspected; answered Run 1 usage was reconciled and successful estimates matched. The failed packet's 16,620 estimate exceeds the configured 16,384 serving context. The exact installed model architecture advertises 32,768, but its model config pins `num_ctx=16384`. A separately reviewed context-profile change is required. Any such change requires active-session coordination and an exclusive model/profile/server maintenance lease; it must not be attempted in this JIT or during normal shared inference. Do not change the structured request, model-visible state, evidence, option IDs/descriptions/order, decision packet, simulation rules, provider or fallback configuration. Do not probe with direct generate/chat or retry Run 1.

**Execution gate:** Tasks 3-5 are blocked unless Task 1 proves the unchanged decision fits within the verified `16384 - 1` budget, or a separate context-profile JIT has been independently reviewed and its approved maintenance completed and verified. If that profile changes, refresh this JIT against the new source/profile and obtain a new exact review before creating a run. A reviewed context-profile plan by itself does not clear this gate.

**Tech stack:** Python/Django, pinned `d1:3b` System One context profile, tokenizer SHA pinned in `world/provider_catalog.py`, isolated MySQL run database, standard loopback API and the existing read-only route SQL design.

## Global constraints

- Read `docs/v2/simulation-invariants.md`, the Stage 3 row in `docs/v2/roadmap.md`, its feature-map disposition, and `docs/v2/codex-and-personal-knowledge-design.md` before touching model input. Follow `.agents/skills/simulation-modeling/SKILL.md` and the local repository contributor entrypoint.
- Keep Run 1 and its database, API logs, controller monitor, receipt and diagnostic evidence preserved. Do not retry its failed request, resolve its pending decisions, change its status, clear its database, or use its partial route events to pass the route gate.
- Keep System One inference on the shared resident alias at the explicitly pinned `http://127.0.0.1:11537`; verify the API process, controller argument and `.env` all select that exact endpoint. Before the first request, check both endpoints, alias digest/context/template/tokenizer, GPU, Stage 1 caller status and System One readiness. `fallback_ready=false` only covers the System One Jev chain; it does not disable Qwen's OpenRouter fallback in notice generation or interpretation.
- Inspect the current `storm_hotel` source and ordinary run path to determine whether guest-notice posting or board-read activities can naturally complete during `64800..151200`. If neither can occur, record the source-path evidence and do not issue notice requests. If either can occur, preflight and pin Qwen `qwen3.5:4b` separately on its configured `OLLAMA_BASE_URL`: exact endpoint/version/digest, model/template/context and generation settings, residency/load ownership and GPU headroom. Confirm the run process has no OpenRouter credential or other route to hosted notice fallback; verify this independently from System One `fallback_ready`. Count and reconcile notice attempts/outcomes separately from System One decisions. Do not seed notices, force board reads, issue synthetic Qwen calls or warm either model. On an unverified notice path, unexpected hosted attempt or profile drift, stop and preserve the run.
- If the pinned d1 alias is absent, record one temporary load owner before the first ordinary System One resolve. No direct generate/chat/warm-up calls for d1 and no server setting changes.
- Make a new isolated worktree/database for the fresh route-baseline run. Apply its migrations, start one API process, confirm `schema=current`, exact endpoint and fallback-disabled readiness, and use the standard run API only.
- Preserve every person's frozen context, history, eligible options and choice consequences. Do not infer attention, notice reading, beliefs or route exposure from arrival alone. The complete interval is `64800..151200` under scenario `storm_hotel`, 100 people, seed `20261213`, provider `system_one`, current default meal/staff settings.
- A corrected admission estimate does not establish choice-quality equivalence. Describe the result as route feasibility under the pinned d1 profile and current source, one seed only. Do not claim a population rate or notice effect.
- Keep outputs metadata-only. Do not persist packet text, prompt text, option content, person identifiers, provider response bodies, credentials or the raw fallback diagnostic record.

## Task 1: Reconcile the exact d1 decision path and usage evidence

**Files:** `world/systemone_context.py`, `world/test_decision.py`, read-only Run 1 database packet.

1. Inspect the pinned Ollama v0.40.21 `/v1/systemone` handler, d1 encoder and native runner path, plus the exact installed model's advertised System One template. Record source/version identities. Confirm the later simulation decisions used typed choice scoring; account for the earlier rejected empty-prompt `/api/generate` attempt and verify that it produced no text or model load. No `/api/chat` request was made.
2. Reconfirm the exact Run 1 database identity before any read-only inspection. Reconcile answered-attempt `input_tokens` against the saved client token count and verify the local provider's equality guard (`world/decision.py`). Rebuild only metadata for the failed body in memory; never print or persist packet text, prompts, option content or person identifiers. Emit only counts, token-count differences, bounds and packet hashes.
3. Determine whether exact endpoint input for the failed body can be derived from the pinned d1 runner/template without making a provider request. Compare that count plus reserve against 16,384. Do not submit a probe or treat client-only whitespace compaction as endpoint fit.
4. If the unchanged request fits, prepare only a justified falsifiable estimator test using synthetic non-personal fixtures and obtain review before source edits. If it does not fit, prepare a separate JIT for evaluating a larger verified context profile, including model maximum, server configuration, maintenance lease, rollback and fresh isolation. If neither can be established offline, stop and preserve the evidence without another run.

**Exit:** either exact accounting proves the unchanged request fits, or a reviewed context-profile maintenance JIT is ready. No source change, profile maintenance or inference call is allowed on an unproven estimate.

## Task 2: Review and integrate any justified estimator correction

**Files:** `world/systemone_context.py`, `world/test_decision.py`, this JIT.

- Obtain fresh exact-head independent review focused on exact server/client context-accounting parity, option/evidence preservation and regression coverage.
- Address actionable findings and repeat the review against the final exact head. If the needed change would alter the model-visible state or prompt, stop for a new JIT rather than treating it as an estimator correction.
- Publish a draft PR. Merge only after fresh independent review and required checks are green. Fast-forward the main checkout after merge. Any model-visible prompt change requires its own JIT and product review.

## Task 3: Prepare a fresh isolated unforced full-day run

**Files:** a new linked worktree from the updated `main`, its private Compose database/API, new scratch controller/receipt/monitor under a unique Stage 3 scratch directory, shared `resources.md` and Stage 3 card.

- Follow `.agents/skills/local-simulation-operations/SKILL.md` and `.agents/runbooks/local-simulation-schema-and-runs.md`. Use a fresh environment and DB; do not reuse Run 1's DB or delete its volume.
- Do not begin Tasks 3-5 unless the execution gate above is satisfied. If the failed decision exceeds the current context budget, stop after preparing the separate maintenance JIT; do not make a fresh run attempt under the known-insufficient profile.
- Refresh Stage 3 from current `origin/main`, read `showmigrations --plan`, migrate only the new DB, restart its own API and verify health `schema=current`.
- Build a metadata-only controller that creates exactly one run and uses standard resolve/advance endpoints. Use bounded `GET /api/runs/{id}/events/?limit=100&before_sequence=...` pages for operational event-kind counts, discarding person actors and payloads. Keep controller writes to time/revision/boundary/counts, safe event kinds and API timings.
- Extend the controller preflight to assert the explicit System One endpoint is `11537` and separately establish whether the run can reach notice generation/interpretation. If it can, verify Qwen's exact local profile and that hosted notice fallback credentials/routes are absent; System One `fallback_ready=false` is not sufficient. Record separate, metadata-only notice-provider counters. Do not add any synthetic request.
- Review the exact controller and its database/API/provider fences before the first call. Use one process-wide per-worktree lock so alternate receipt or monitor paths cannot launch a second controller for the same DB.
- Recheck the coordinated shared-model caller and endpoint immediately before the first resolve that may invoke System One. Preserve one outstanding request per Stage 3 session. Keep the run unforced: no manual choices, injected events, notice treatment, path edits or board exposure.

## Task 4: Run, reconcile and measure route feasibility

**Files:** new isolated DB/run; scratch run receipt, JSONL monitor, API logs and post-run SQL outputs.

- Create a fresh 100-person `storm_hotel` run with seed `20261213`, `system_one`, standard settings and start time 64800. Verify its source SHA, pinned profile and reviewed context-accounting mode in the receipt.
- Advance one standard boundary at a time through 151200 inclusive. Stop and preserve on context failure, provider/API error, uncertain claim, endpoint/profile mismatch, no progress or overshoot. Never retry an uncertain resolve.
- After the final resolve or stop, keep the API alive for five seconds, reconcile run-scoped provider attempts against the diagnostic JSONL, then record expected/recorded/missing counts without copying raw diagnostic records. Do not unload the shared model.
- If the interval is incomplete, do not run route SQL or count partial routes as a pass. Prepare a separate JIT for the evidenced blocker.
- If settled, freeze and independently review exact run-scoped SQL. Start with database identity; count event-link integrity; group `person_arrived` at `corridor-f0` by role/activity/position and role/location/position; include meal, staff-room offer, notice and provider-attempt covariates; return counts and distinct people only.

## Task 5: Apply the Stage 3 gate and hand off

- Pass only when the full 64800..151200 interval is settled, event-link integrity is zero, and at least two distinct guests arrive at `corridor-f0` as intermediate locations.
- Report one-seed route feasibility under the pinned d1 profile and current source. Do not claim calibration, unexposed routes, notice effect or population frequency.
- On pass, prepare a separate reviewed owner-scoped board-exposure JIT using current `main`; on failure/incomplete, preserve evidence and prepare the next narrow follow-up JIT. Do not update the Stage 3 roadmap/feature-map disposition unless the gate evidence changes it.
- Update the Stage 3 coordination card with exact source/run/database identities, review/merge status, evidence paths, limitations and shared-model ownership. Close the provider ownership interval only after no request remains in flight; leave the resident model loaded for other sessions.

## Review focus

- Does the plan distinguish client-side estimation from the endpoint's d1 native rendering and token usage?
- Is the d1 route correctly distinguished from generic `/api/generate` and `/api/chat` calls?
- Is exact input accounting grounded in the pinned Ollama version, installed model template and observed answered-decision usage?
- If more context is needed, does the follow-up require an exclusive maintenance lease and verify the model's actual supported maximum?
- Does the prompt still expose causal reasons and owner-specific evidence without truncation, omission or cross-person projection?
- Does the next controller use current-main event history pages without persisting person identifiers or packet text?
- Are Run 1 and the new run/database fully isolated, with no retry or accidental reuse?
- Does any conclusion distinguish route opportunity from notice exposure, attention, belief and action?
