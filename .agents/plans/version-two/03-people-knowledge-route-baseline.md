# Stage 3 unforced route baseline plan

> **For agentic workers:** Use the `manual` execution lane after plan review and resource preflight. Steps use checkbox syntax for tracking.

**Goal:** Measure whether ordinary, unforced guest routes produce intermediate arrivals at the preselected `corridor-f0` node during a full hotel day, before any board-exposure study.

**Architecture:** Create one fresh, isolated 100-person run on current `main` using the normal System One provider path, then extract route aggregates from its own database after the full interval is settled. A scratch-only API controller advances the run through the standard resolve/advance endpoints and records bounded operational metadata. No notice treatment, path edit, scripted decision, or forced read is introduced.

**Tech Stack:** Django/MySQL isolated worktree environment; local d1 System One provider; loopback run API; reviewed scratch-only controller; read-only MySQL aggregate query.

**Spec:** `docs/v2/roadmap.md` Stage 3; `docs/v2/simulation-invariants.md`; `docs/v2/codex-and-personal-knowledge-design.md`; `docs/v2/feature-map.md`. The prior source-only JIT27 plan is preserved in its separate dirty worktree and is not an execution source.

**Execution Strategy:** `manual` - environment, provider, long-run and source-integrity gates are coupled operational steps. The controller and exact query each require fresh independent review; there are no independent implementation tasks to delegate.

## Source Boundary

At planning base `0cb756b8dabd3a0021286aa5e30bc536acb0ff55`, `world/engine.py` records discrete `person_arrived` events as route segments arrive. Route arrival does not itself expose the board or create notice evidence. PR #121 adds ordinary party-meal proposals, invitations and responses with shared table allocation; this current behavior can affect evening routes and stays unforced in the baseline. Source defaults remain four meal slots, 900-second preparation and table capacities 2 and 4. Report aggregate party-meal events by kind and simulation-time bucket alongside naturally occurring notice-post/read counts and their timing as covariates. Do not induce either behavior. PR #126 corrected Stage 7 documentation only; the Stage 3 row remains pending with route baseline before board exposure. This run measures route feasibility under current ordinary progression; it cannot support a claim that routes were unexposed or establish a notice effect. Main adds fallback-diagnostic scheduling in `world/decision.py`. Its Stage 7b.2 plan and runbook clarify that reaching the Jev provider stage may fail during configuration or credential validation before any outbound hosted request. With `fallback_ready=false`, no outbound hosted Jev request is possible, but if local System One fails the provider chain can still record a failed Jev attempt and schedule a sanitized, run-independent diagnostic asynchronously. The queue is bounded and has no public drain/status API. After the last request settles on either a complete or incomplete run, keep this API process alive for a five-second write opportunity, then inspect only this worktree's `.local/diagnostics/provider-fallbacks.jsonl` and the API process stdout/stderr files captured in scratch. Reconcile diagnostic entries with persisted provider-attempt evidence and report expected, recorded and missing counts plus any logged drop/write-failure warning. Do not copy raw diagnostic records into aggregate output. Treat a mismatch or unavailable log as diagnostic evidence loss and preserve it as a limitation; do not infer that no Jev attempt occurred from an empty log. Recheck these paths at the exact run source SHA.

## Global Constraints

- Start from the latest fetched `origin/main`; current planning base is `0cb756b8dabd3a0021286aa5e30bc536acb0ff55` (merged into this isolated branch). PR #121 adds party-meal behavior and migration `0046_shared_party_table_allocation`; PR #126 updates Stage 7 documentation only. PR #125 changes managed worktree setup by adding a native-AIO-off default to generated worktree environments and explicit `starting`/`ready` marker recovery. This worktree's DB was initialized before PR #125, is healthy, and has a legacy marker without `setup_state`; do not rerun setup or recreate its volume. Its live MySQL settings were verified as `innodb_read_io_threads=4`, `innodb_write_io_threads=4`, and `innodb_use_native_aio=1` after recovery from the recorded AIO startup failure. Preserve that per-instance deviation and record it in the run receipt/final report. Before app or run use, apply the newly pending `0046_shared_party_table_allocation` migration to this worktree DB with its private environment, restart this worktree's API, and verify `schema=current`; do not use `worktree-setup` against this legacy-marked ready DB. If `origin/main` changes before execution, refresh this plan and branch and obtain a new exact-plan review before setup.
- Use scenario `storm_hotel`, `person_count=100`, seed `20261213`, provider `system_one`, and current default meal/table settings (4 meal slots, 900-second preparation, table capacities 2 and 4). Do not change options after observing outcomes.
- Run from simulation time `64800` through `151200`, inclusive. This is one 24-hour interval; route counts are a feasibility observation for one seed, not a calibrated population rate.
- Use only the isolated worktree's Compose database and loopback API. Never connect to, migrate, advance, pause, resume, clear or copy another session's database/run.
- Follow the current shared-model policy: coordinate the designated endpoint with Session 1, use one resident d1 model on one endpoint, and do not load a second copy. If the pinned model is absent and both endpoints remain empty, prefer the configured proxy `127.0.0.1:11537` unless fresh coordination designates another endpoint. Agree on one temporary load owner and endpoint before run creation; before any load-triggering call, record the owner, endpoint, pinned model/profile, single caller, GPU headroom, scope and release condition in shared `resources.md`. This d1 model advertises only `decision` and `vision`; its endpoint rejected the generic empty-prompt `/api/generate` preload, so do not use generic generate/chat or synthetic warm-up decisions. If d1 is not resident, create the one unforced run only after its installed digest/template/context and tokenizer, endpoint, fallback-disabled API, and load ownership are verified. The first ordinary `resolve` request that actually invokes System One owns the load; after that request settles, verify the one pinned model resident via `/api/ps` before advancing. If a boundary requires no provider attempt, keep the same load owner and proceed normally until the first real System One attempt. Stop and preserve if a provider attempt occurs without the pinned model becoming resident. If load ownership or endpoint is uncertain, stop before run creation. Keep at most one Stage 3 provider request in flight; the current `resolve_decisions` loop processes the frozen decision rows sequentially. Recheck endpoint/model status and Stage 1 caller state immediately before the first request. Normal inference does not require an exclusive lease; reserve exclusivity for model/profile/server maintenance only.
- Keep the worktree database on repository MySQL 8.4 defaults unless its isolated startup fails with Linux native-AIO `io_setup()` `EAGAIN`. If that occurs before run creation, preserve container logs and counters. Before deleting anything, write a predelete evidence bundle containing the exact worktree manifest with its creation time and unique project/database/port identity, `worktree-remove --check` output, project-filtered `docker ps -a` evidence showing only this session's failed DB container, its initialization logs, a fresh registered-port listener check, an inventory showing no run receipt/monitor and no controller invocation, and the setup-code path showing that health is awaited before migrations. Verify that bundle against the live state; if any point is uncertain, preserve and stop. Then use only the named `worktree-remove --apply` command for this owned project/volume. Recreate only this worktree database with `innodb_read_io_threads=4` and `innodb_write_io_threads=4`, the documented per-instance workaround for shared Linux AIO limits ([MySQL 8.4 reference](https://dev.mysql.com/doc/refman/8.4/en/innodb-parameters.html)). Apply these only by a temporary edit to this worktree's tracked `compose.yaml`; verify they appear in the exact MySQL server before proceeding. Keep that temporary command while `worktree-setup --apply` applies migrations, then restore `compose.yaml` before Django/API/runtime work. Do not change host `aio-max-nr`, any other container, or shared Docker configuration. Record the actual MySQL thread/AIO settings and mark this runtime deviation in the run receipt and final route-gate report; this feasibility study makes no database performance claim. If this isolated retry fails, preserve it and stop.
- Require the exact pinned local System One profile and `fallback_ready=false`; do not copy or configure hosted credentials. If readiness or local calls fail, preserve the incomplete run and stop.
- Set this worktree's generated `.env` `OLLAMA_BASE_URL` to the coordinated endpoint and explicitly set the same `OLLAMA_BASE_URL` in the Django child environment, because inherited environment values can override `.env`. Keep the worktree's `TYPESAFE_API_KEY`, `OPENROUTER_API_KEY` and `JEV_API_KEY` entries blank, and launch Django in a child process where those credential variables are absent even if the parent shell defines them. Capture the API process stdout/stderr at the named scratch paths. Do not print or copy credential values. Verify `/api/decision-providers/` reports the pinned d1 profile and `fallback_ready=false`; the controller's `--ollama-endpoint` must exactly match the Django child environment value and `.env` before run creation. Stop before run creation if any check fails.
- Do not add a board, post a notice for this study, change paths, insert read events, or induce decision wakeups. Ordinary system-generated notice posting and guest-selected reads may occur; capture aggregate counts and timing as covariates. Route arrival is only an opportunity and does not prove exposure, attention, reading, belief, trust or action.
- Preserve the run and scratch artifacts after any error. No automatic retry of unresolved provider claims; poll existing claim state and stop if ownership remains uncertain.
- Keep packets, prompts, choices, person identifiers/codes, profile values and provider response bodies out of scratch telemetry and aggregate output.

## Review Focus

- The worktree or API points to a non-isolated database; fail before creating a run.
- The endpoint/model identity is uncertain or Stage 3 already has a resolve request in flight; stop and reconcile status. Never load a second copy or change shared server settings for this run.
- Controller confuses a fresh provider claim with a settled decision and duplicates a request; poll once and stop on uncertain ownership.
- The run is incomplete, below 100 people, uses the wrong provider/seed/config, or does not reach sim `151200`; it cannot pass the route gate.
- Event/activity/person/location links are missing, cross-run or actor-mismatched; integrity count must be zero before route results are interpreted.
- Activity-group distinct counts are summed into a cross-activity unique count; the gate uses the explicit location-position summary row.

---

### Task 1: Refresh the source base and prepare an isolated environment

**Files:**
- Read: `.agents/skills/local-simulation-operations/SKILL.md`.
- Read: `.agents/runbooks/local-simulation-schema-and-runs.md`.
- Environment only: generated ignored `.env`, per-worktree virtual environment and this worktree's Compose project/database.

**Interfaces:**
- Consumes: current `origin/main`, the isolated worktree at `C:\Users\hbart\.codex\worktrees\stage3-unforced-route-baseline\survival-simulator`, and the Stage 3 session card.
- Produces: clean current-main source, unique project/database identity, loopback ports, healthy isolated MySQL and Django health `schema: current`.

- [x] Fetch `origin/main` and merge latest `0cb756b8dabd3a0021286aa5e30bc536acb0ff55` into this isolated branch. Refresh source boundaries for PR #121's meal behavior and migration and PR #125's managed-DB setup assumptions; PR #126 is documentation-only for Stage 7.
- [x] Confirm this worktree remains on `codex/stage3-unforced-route-baseline` and has no uncommitted source edits. Do not switch or clean the shared checkout.
- [x] Create this worktree's private Python environment and frontend dependencies, then provision only its generated isolated Compose resources. The DB setup completed before PR #125; preserve that ready DB and do not rerun setup against its legacy marker.
- [x] Initial MySQL startup reported the documented AIO `EAGAIN`; followed the evidence-first Global Constraints recovery and did not retry setup on the partial volume.
- [x] Set this worktree's generated `.env` `OLLAMA_BASE_URL` to the coordinated endpoint; keep `TYPESAFE_API_KEY`, `OPENROUTER_API_KEY` and `JEV_API_KEY` blank. Start one Django process on the generated loopback `DJANGO_PORT` with `OLLAMA_BASE_URL` explicitly set to the same endpoint and all three credential variables absent from its child environment, redirecting stdout/stderr to the named Stage 3 scratch files. The pre-PR-121 API reported `schema: current` and `/api/decision-providers/` reported the pinned d1 profile with `fallback_ready=false`. Do not print or copy credential values. Stop before run creation on any mismatch; preserve the worktree and diagnostic state.
- [ ] Apply pending migration `0046_shared_party_table_allocation` to this worktree's isolated DB after reviewing the updated exact JIT; restart its API and verify `/api/health/` reports `schema: current` and `/api/decision-providers/` still reports the pinned d1 profile with `fallback_ready=false`.
- [x] Record only nonsecret project/database names, ports, source SHA and schema status on the Stage 3 card. Do not print secret values.

### Task 2: Prepare and independently review the run controller

**Files:**
- Create off-repository: `Z:/_agent-scratch/survival-simulator/stage3-route-baseline-20261213/run_baseline.py`.
- Create off-repository: `Z:/_agent-scratch/survival-simulator/stage3-route-baseline-20261213/run-monitor.jsonl` during execution.

**Interfaces:**
- Consumes: Task 1's verified loopback API/isolated database identity, a shared-model preflight and the Stage 3 single-request guard.
- Produces: one controlled run and metadata-only progress records; it must not write to another run or database. Provider access follows the shared endpoint policy and is limited to one outstanding Stage 3 call.

- [x] Implement a small controller that creates exactly one run with `POST /api/runs/` and the frozen config: `scenario=storm_hotel`, `person_count=100`, `seed=20261213`, `provider=system_one`; omit meal/table overrides so current defaults apply.
- [ ] After creation, verify the response and `GET /api/runs/{id}/` show the exact run ID, scenario, provider, seed, 100 people and sim start `64800`; verify the selected database name matches Task 1. Stop without advancing on any mismatch.
- [ ] Before run creation, the controller may accept only an empty shared `/api/ps` plus API readiness `not_loaded` after the pinned installed model/profile, tokenizer, endpoint and `fallback_ready=false` are verified; otherwise require exactly one resident pinned model and no others. Do not call generic Ollama generate/chat or make a synthetic warm-up decision. If initially unloaded, the first normal `resolve/` that has a real System One attempt triggers loading; verify one pinned resident model after that attempt settles and before any advance. If a boundary requires no provider attempt, continue with the same recorded load owner; stop if an attempt settles while the model remains unloaded.
- [ ] Drive only the standard endpoints. When a frozen boundary has unclaimed `pending` decisions, call `POST /api/runs/{id}/resolve/` once. When all frozen decisions are `answered` but the boundary is not yet applied, call `resolve/` once to commit them. If any decision is `failed`, stop and preserve without retry. If any decision has a fresh `claimed` state, poll run detail and do not reissue. Call `POST /api/runs/{id}/advance/` once only when no unapplied decision boundary remains. Never send provider, choice or packet data through a custom path.
- [ ] Advance one standard boundary at a time and inspect the resulting simulation time. If an advance places the run after `151200`, preserve it as incomplete and do not use it to pass the gate; the engine boundary API does not promise a caller-selected endpoint. Stop at `151200` only after that boundary is settled and all decisions are applied. Pause the owned run only after settlement.
- [ ] Emit metadata-only monitor records: wall time, simulation time, revision/boundary, current-boundary applied/pending/claimed/failed counts and attempt/error counts, newly observed event counts by kind, and API timing. Current run detail returns only the latest 150 events, so these event counts are operational observations and can undercount when more than 150 events pass between polls; the final run-scoped SQL query is the complete event evidence. The API exposes no cumulative provider attempt/fallback totals, so obtain those in the post-run read-only provider summary. Do not log packet contents or person identifiers. If Stage 7 changes the run-detail contract before execution, refresh and re-review this controller/JIT interface.
- [ ] Stop and preserve the run on an API error, local provider rejection, context limit, duplicate/uncertain claim, absent progress, unexpected provider/fallback, or identity mismatch. If resolve returns HTTP error, never repeat it; do one read-only run-detail read plus /api/ps and provider-readiness inspection, record only sanitized status/count/residency metadata, then stop. If a read fails or a claim remains, record unresolved ownership and preserve without retry.
- [x] Obtain independent review of the exact controller SHA and its run/database/provider fences before the first call. The Stage 1 owner's dinner-only controller is not a valid full-day source or reusable full-day driver.

### Task 3: Run the unforced full-day baseline

**Files:**
- Read/write: this worktree's isolated Compose database and API only.
- Write: `Z:/_agent-scratch/survival-simulator/stage3-route-baseline-20261213/run-monitor.jsonl` and run receipt.

**Interfaces:**
- Consumes: reviewed controller, exact current-main source, pinned provider profile, shared-model endpoint coordination and isolated run config.
- Produces: a settled or explicitly incomplete run with a source receipt and privacy-bounded run telemetry.

- [ ] Before creating the run, coordinate the single designated endpoint and check current Stage 1 caller/loader status, endpoint model residency/version, GPU/provider state, pinned System One digest/template/context/tokenizer and `fallback_ready=false`. If d1 is absent, verify the installed profile and that no other model is resident, then record the designated temporary load owner, endpoint, model/profile, single caller, GPU headroom, scope and release condition in shared `resources.md`. Create the one run without sending a provider request. Do not use `/api/generate`, `/api/chat`, a synthetic warm-up decision or any provider path outside the normal run API.
- [ ] Immediately before the first provider-triggering request, refresh Stage 1 caller status and endpoint/model state. Keep Stage 3 to one outstanding resolve request at a time.
- [ ] Confirm the Task 1 API process remains the sole owner of this worktree's loopback port, with the coordinated endpoint, hosted fallback disabled, and controller `--ollama-endpoint` exactly matching the API child environment and `.env`, before the first request.
- [ ] Record the Stage 3 shared endpoint and run scope in the session card/resource notes, including the single-request limit and the next preflight checkpoint. Reconcile any endpoint or caller change before the next resolve call.
- [ ] Run the independently reviewed controller once. If no d1 model was resident at run creation, let the first normal `resolve` that requires System One trigger the only initial load. Verify `/api/ps` and provider readiness report exactly one pinned model after that request settles and before any advance. If the boundary has no provider attempt, continue normal progression with the same temporary load ownership; stop if any provider attempt settles without the pinned model resident. Do not manually choose decisions, inject events or create an exposure treatment.
- [ ] Monitor simulation-time progress, decision reasons, provider attempts/errors/fallback, identical same-owner/same-time packets or choices, event/decision rates, engine/API/database time and storage. With `fallback_ready=false`, hosted Jev requests remain disabled, but a failed local request may still create a failed Jev attempt and asynchronously queue a sanitized run-independent diagnostic. Preserve an uncertain in-flight request until resolved.
- [ ] When the run settles or stops incomplete, retain its state and wait five seconds with the API process alive. Read only this worktree's diagnostic JSONL, API stdout and API stderr; reconcile expected Jev attempts with recorded entries and record any evidence loss. The application does not expose a queue-drain/status API, so any count deficit remains unresolved rather than being attributed to an inferred cause. If the run does not reach the interval, classify it as incomplete, preserve all state, and do not use partial counts to pass the gate.
- [ ] Verify the Stage 3 resolve call is complete and no Stage 3 provider request remains in flight. Notify Session 1 once with the endpoint use and completion state; do not unload the shared model or alter server settings.

### Task 4: Freeze, review and execute the route aggregate query

**Files:**
- Create after Task 3: `.agents/plans/version-two/03-people-knowledge-route-baseline.sql`.
- Write off-repository: `Z:/_agent-scratch/survival-simulator/stage3-route-baseline-20261213/database-identity.json`, `integrity.json`, and `route-aggregates.csv`.

**Interfaces:**
- Consumes: Task 3's settled run receipt and exact generated database/run identifiers.
- Produces: reviewed, read-only route aggregates for `corridor-f0`, interval `64800..151200`, and a zero/nonzero linkage integrity result.

- [ ] Freeze SQL with exact `DATABASE()`, run ID, seed, source SHA, interval and `corridor-f0` predicates. Begin with a database identity check; stop unless it matches.
- [ ] In one read-only consistent snapshot, count all in-interval `person_arrived` events in this run with missing or cross-run activity/person/location links or where the linked person's code is absent from `actors` (the route event writer omits explicit actor codes, so the persistence layer must apply its documented `person_id` fallback). Additional legitimate actors are allowed; require owner membership, not exact actor-list equality. Require zero before interpreting the aggregate.
- [ ] For valid `person_arrived` events at `corridor-f0`, join activity, person and location within the same run. Classify `destination` when the arrived location is the activity target, otherwise `intermediate`.
- [ ] Return activity-detail aggregates grouped by role/location/activity/position and a cross-activity location-position summary grouped by role/location/position. Include counts and distinct people, not person IDs/codes. Also return aggregate party-meal event counts by kind and simulation-time bucket, notice-post/read counts by kind and simulation-time bucket, and provider attempt outcome/fallback/error totals from saved decision evidence, with no person identifiers.
- [ ] Obtain fresh independent review of the exact SQL and expected output schema before execution. The old JIT27 query review does not cover this run/database/SQL.
- [ ] Execute the reviewed SQL once against the owned isolated database after run settlement. Save only the database identity receipt, integrity count, aggregates and SQL/output hashes.

### Task 5: Assess the gate and hand off the next Stage 3 slice

**Files:**
- Update: this plan and `Z:/_agent-scratch/survival-simulator/roadmap-coordination/sessions/stage3-people-knowledge-communication.md`.
- Update `docs/v2/roadmap.md` and `docs/v2/feature-map.md` only if this evidence changes their current disposition.

**Interfaces:**
- Consumes: independently reviewed controller, run receipt, SQL/output hashes, identity and integrity receipts, and aggregate rows.
- Produces: route gate pass/fail/incomplete with a narrow board-exposure next-step decision.

- [ ] Independently audit run identity, source SHA, provider history, interval, event-link integrity and output grouping.
- [ ] Pass only if the `location_position_summary` row for `(guest, corridor-f0, intermediate)` contains at least two distinct guests, the full interval is covered, and integrity errors equal zero.
- [ ] Report this as one-seed route feasibility under ordinary progression, not a population frequency, attention/read rate, unexposed-route result or board-exposure effect. Include naturally occurring notice counts and timing as context only.
- [ ] On pass, refresh and review a separate owner-scoped board-exposure JIT using the run result and current main. On fail or incomplete, preserve evidence and prepare a separate layout/run JIT; do not change nodes or add exposure in this plan.
- [ ] Update the Stage 3 roadmap/feature-map disposition only if the gate result supports it. Record artifact locations, limitations and shared endpoint use/completion on the Stage 3 card.
