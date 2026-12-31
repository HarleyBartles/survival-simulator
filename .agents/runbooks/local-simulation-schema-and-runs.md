# Local simulation schema and run lifecycle

Use this runbook whenever starting the local v2 app after pulling code, changing Django models or migrations, debugging run creation or selection, or refreshing data after a schema or ruleset change.

For linked worktrees, use the lifecycle below. Each worktree has separate loopback ports and a project-scoped database; do not point one checkout at another checkout's database.

## Linked-worktree environment lifecycle

- Bootstrap only the exact target worktree with `python tools/run.py worktree-bootstrap --apply`. Run Django commands through `python tools/run.py worktree-python -- ...`; Django tests use the ordinary test-database create/destroy lifecycle. Keep one test runner per helper schema.
- The generated ignored `.env` and ownership marker belong to that worktree. Never copy credentials or resource identifiers from another checkout. Before the first API/test use, derive the environment identity from this worktree and verify its live Compose project, database/user, container, volume, network and ports match. A mismatch is a hold point.
- Before removal, confirm the exact helper is disposable and contains no run/evidence state that must be retained. Use `python tools/run.py worktree-remove --check --worktree-root <path>` and then `--apply` for that same verified path. Verify only that project's containers, volume, network and listeners are gone. Never use broad Docker pruning.

At owner handoff, include a fresh exact-project disposition: cleaned and verified absent, or retained with owner, purpose, data classification and a finite recheck/release event. Managers may reconcile live projects against owner cards at handoffs/main cuts, but unknown or owner-private state is held for owner verification. This inventory is not a global reservation or deletion schedule.

For normal full and parallel Django validation, use the default create-and-teardown lifecycle:

```powershell
python manage.py test --parallel 4 --noinput
```

For a linked worktree, run the same command through `python tools/run.py worktree-python -- ...`. Reserve `--keepdb` for deliberate repeated local runs when retained schemas are known current and startup savings matter. It can reuse stale MySQL worker clones, so it is not the routine full-suite path or a recovery mechanism.

## Sequential study runs and completion evidence

For a sequential comparison, one isolated worktree/API/database can hold a fresh run record per study arm when run configuration and mutable simulation state are scoped to each run. Use a separate project only when the reviewed plan names a real need for parallel execution, a different source/configuration pin, or database-level isolation. Never reuse or continue an earlier arm's run unless the plan explicitly studies continuation.

Do not treat an API `complete` status alone as proof that a planned observation target was reached. Compare the persisted simulation time and boundary with the JIT target or exclusive observation end; inspect pending decisions and due work when early termination is unexpected. Mark an early exit incomplete, reconcile its saved evidence, and withhold success-only analysis until the target and evidence conditions are met. A status can describe an engine terminal condition while the planned run remains incomplete.

## Start or refresh the app

1. From the repository root, inspect pending migrations with `python manage.py showmigrations --plan`.
2. Apply them with `python manage.py migrate` before starting or using the API.
3. Restart the Django process after applying migrations. The API health endpoint must return `schema: current`:

   ```powershell
   Invoke-RestMethod http://127.0.0.1:8011/api/health/
   ```

4. Start or refresh the React dev server, then verify run listing and run detail through the UI. Django derives schema readiness from the migration graph and refuses application routes with HTTP 503 plus pending migration names if the schema is behind. `/api/health/` remains available to explain readiness; do not work around the guard or introduce a second handwritten schema-version constant.

For v3, `/api/health/` reports API, MySQL and migration readiness; `/api/decision-providers/` reports provider readiness. Neither is a Run-worker health check. A v3 Run detail includes `worker_lease.status` (`unclaimed`, `active`, or `expired`), which is only a lease observation. A queued command remains queued until a worker commits its receipt; do not treat an active lease as proof that a particular command completed.

During v2 development, start Django from the repository root with the command in [README](../../README.md), without `--noreload`. Start `manage.py run_runtime_worker` in a separate terminal and keep it running while issuing Run commands; it polls committed SQL commands and owns the in-memory Run runtimes outside the request process. If a server already owns port 8011, inspect that process and restart the existing server when it belongs to this checkout; do not start a second listener. The autoreloader may use a parent and child Python process, but only one process should listen on the API port. A `--noreload` process continues serving the Python code it imported at startup and must be restarted after code changes. Restart the runtime worker after changing its code as well; queued commands remain durable for the worker to reclaim.

## Local System One provider setup

The default provider for new runs is local d1 System One, with hosted Jev fallback. Provider readiness is reported separately at `GET /api/decision-providers/`; `/api/health/` reports only database and migration readiness. A provider can report `not_loaded` before the first decision and still be usable. The first inference loads the model; readiness does not download or load it.

The local adapter is deliberately pinned to the verified profile: Ollama `0.40.21`, alias `d1:3b-v2-32768` (digest `b914d2c69dc5c8ab442dc7ebbdd53c3d0abaa2fdc8a1b8a4c4248be33c250ffa`), its System One template, and `num_ctx=32768`. Each System One HTTP request has a 60-second timeout so the initial inference can load the local model; an ambiguous inference timeout still stops automatic retry and Jev fallback. The original `d1:3b` digest remains at `num_ctx=16384` as historical profile data and is not the current application default. The default tokenizer file path is `%LOCALAPPDATA%\survival-simulator\systemone\d1-tokenizer.json`; it is not stored in Git because the tokenizer asset has its own LFM1.0 license. Install the exact file from the pinned Hugging Face revision and verify its digest:

```powershell
$tokenizerDirectory = Join-Path $env:LOCALAPPDATA 'survival-simulator\systemone'
New-Item -ItemType Directory -Force -Path $tokenizerDirectory | Out-Null
$tokenizerPath = Join-Path $tokenizerDirectory 'd1-tokenizer.json'
Invoke-WebRequest 'https://huggingface.co/LiquidAI/d1-3B/resolve/da1fe36a861f24690f27f622dca1d8688503d113/tokenizer.json' -OutFile $tokenizerPath
$expectedTokenizerSha256 = '8096ecb9f54599d756c8de728a598a340bc1e43c0deb77ddd62456c38349fcee'
$actualTokenizerSha256 = (Get-FileHash -Algorithm SHA256 $tokenizerPath).Hash.ToLowerInvariant()
if ($actualTokenizerSha256 -ne $expectedTokenizerSha256) { throw "Pinned tokenizer digest mismatch: $actualTokenizerSha256" }
```

If the tokenizer digest differs, do not run local inference. If alias `d1:3b-v2-32768` is missing or its digest/context/template differ, stop and stop and ask the Session Manager to reconcile the serving profile; do not pull or substitute the original `d1:3b`, create an alias ad hoc, or change Ollama server settings. Set `SYSTEM_ONE_OLLAMA_BASE_URL=http://127.0.0.1:11537`, `SYSTEM_ONE_MODEL=d1:3b-v2-32768`, `SYSTEM_ONE_EXPECTED_CONTEXT_TOKENS=32768` and `SYSTEM_ONE_OUTPUT_RESERVE_TOKENS=1`. Keep generic `OLLAMA_BASE_URL` for Qwen notice generation and interpretation (default `http://127.0.0.1:11434`). The optional `SYSTEM_ONE_TOKENIZER_PATH` override is read from the process environment; normally leave it unset to use the LocalAppData default. Provider readiness confirms the supported version/model/context profile and whether hosted Jev fallback is configured. Do not expose provider credentials or non-loopback endpoints in the UI.

If Ollama settings change, restart the Ollama process and Django, then query `/api/decision-providers/` before creating a run. Use the UI's readiness detail to distinguish unsupported version, missing model, unavailable service and model not yet loaded. Keep provider choice fixed on each run; changing the selector affects new runs only. Local calls and Jev fallback use the same frozen decision packet, and each person's ordered attempts and usage are visible in that person's inspection panel.

The default `JEV_ROUTE` is `openrouter`. Store its credential in Windows Credential Manager as `openrouter:api`; do not place provider secrets in either primary or generated-worktree `.env` files, MCP client configuration, shell history, command arguments, logs, tests, profilers or browser state. The primary-checkout MCP lifecycle and linked-worktree `worktree-python` launcher retrieve the credential only when constructing the child environment for `manage.py runserver` or `manage.py run_runtime_worker` and only for the OpenRouter route. An explicit `JEV_ROUTE=typesafe` remains respected and never receives the OpenRouter credential. Missing or unavailable OpenRouter credentials do not block local System One or startup, but hosted fallback is unavailable. `/api/decision-providers/` exposes only `fallback_ready`; true means the API has a configured fallback credential, not that the credential is valid or that the worker received it. The worker receives its own environment at launch, so restart both API and worker after credential changes. Use a controlled provider-backed worker decision to verify service validity when the goal authorizes a Run; do not create a Run just to inspect the credential value.

## Per-run schedules and observation windows

New runs may provide partial `schedule.meal_windows` and `schedule.staff_breaks` overrides in the run-creation API. Omitted entries keep the current normal schedule. Times are integer seconds since midnight; 86,400 means the exclusive 24:00 endpoint. The persisted run contains the fully resolved schedule, which does not change when catalog defaults are updated. The current interface permits meal-window overrides and post-18:00 staff-break overrides only. Meal windows must be ordered, nonoverlapping and covered by on-duty cooks; cook breaks cannot overlap meal service. Bootstrap continues to hand off at 18:00.

For a shifted-dinner observation, include the schedule with the run-creation request and set `observation_end_seconds` to the absolute simulation time where the first interval should stop. For example, dinner 20:00-22:00 with a 23:00 exclusive end uses `72000`, `79200` and `82800`. When the engine reaches the end it persists an end event and pauses. Continuing an ended interval requires an explicit later `observation_end_seconds` or JSON `null` to continue without a cap. Events due exactly at the old end remain pending until that explicit continuation, then run once at their original simulation time. Omitting both fields retains the ordinary schedule and unbounded run.

The local Django development server auto-reloads when Python source changes. Do not edit live application code while a user is actively advancing a run unless the interruption is coordinated: an in-flight UI request can fail with a Vite proxy 502 while Django restarts, even though the saved boundary remains intact. Finish or pause interactive run inspection first, or use an isolated server and database.

## Refresh retained parallel Django test schemas

The primary checkout's `tools/refresh_test_schemas.py` is the scoped recovery for retained MySQL test schemas. It verifies the main checkout's managed Compose/database identity, derives the configured Django test base and numeric worker clone names itself, acquires the same MySQL advisory lock used by the configured Django test runner, and refuses active connections to those exact schemas. Do not run another test command while checking or applying a refresh.

First inspect the exact scope. `--check` is read-only:

```powershell
python tools/refresh_test_schemas.py --check --parallel 4
```

It reports the connected MySQL server UUID, application database name, exact test base and clones, each schema's current migration state, and active test-schema connections. It accepts no schema-name argument. Stop if the application name collides with a Django-derived test name, the managed identity does not match, or another test operation owns the lock.

When the test base can migrate forward, refresh only existing stale clones:

```powershell
python tools/refresh_test_schemas.py --apply --parallel 4
```

The command applies current migrations only to the exact test base, then uses Django's MySQL clone lifecycle to rebuild existing stale clones. Absent clones and clones already at the current migration graph remain untouched. Django 6.1.4 MySQL with `--keepdb` can leave an existing parallel clone as-is instead of copying the migrated base, so `--keepdb` alone does not repair stale clones.

If the test base is too structurally inconsistent to migrate forward, `--apply` stops without dropping it. After a fresh exact-scope check, the explicit recovery is:

```powershell
python tools/refresh_test_schemas.py --recreate-base --apply --parallel 4
```

This invokes Django's `create_test_db()` only for its derived test base, then rebuilds only the existing stale clones. The application database, its Runs, other schemas, Compose services and volumes, and grants are outside the operation. Verify these sentinels after recovery. If identity or ownership remains uncertain, stop instead of using manual `DROP DATABASE`, wildcard SQL, broad grants, or worktree/Compose cleanup. For an absent test base, use a standard confirmed-target `manage.py test --noinput` invocation; do not pass `--keepdb` when stale clones need fresh creation.

Linked worktrees use their own generated marker, `.env`, Compose identity, and project database. Their standard `worktree-python -- manage.py test --noinput --parallel 4` uses Django's ordinary test-database lifecycle and may recreate only that isolated worktree's test base and clones. Keep one top-level test command per helper. Do not point a test runner at another checkout's database.

## After an incompatible ruleset or schema change

V2 does not promise compatibility with old prototype runs. Once a change intentionally makes existing local runs incompatible, and clearing those disposable runs is authorized, clear them through the named command:

```powershell
python manage.py clear_simulation_runs
```

The command prompts before deleting all simulation run state. `--yes` is for an already-authorized scripted reset. It does not touch Django auth/admin tables or other databases. Then create a new run from the UI and verify it can be selected, inspected and advanced.

Never delete migration files or edit `django_migrations` rows to bypass schema alignment. Make a real forward migration, apply it, restart Django, and confirm `/api/health/` reports `schema: current`.

Some schema changes require clearing stored runs because their missing historical facts cannot be recovered. In particular, migration `0025_activity_resource_requested_at` cannot reconstruct when already-running or waiting activities first requested their shared resource. After applying that migration, clear old disposable runs with `clear_simulation_runs` before advancing them; do not guess their FIFO order from activity creation sequence. Create a fresh run after the backend restart and health check.

## Recover an interrupted run

The current engine persists timed activity state and frozen decision requests in MySQL. Before restarting Django, allow any request in progress to finish when possible; a provider response that arrived but was not saved may be requested again after recovery. A restart does not advance simulation time.

After restart, open the run again and inspect its decision banner and people/activity state:

- A decision with `pending` or `failed` status can be resolved through the usual UI action.
- A `claimed` decision younger than the configured real-time claim timeout is still treated as owned by a potentially live provider request. The UI reports its age and does not advance the simulation while it is unresolved.
- A `claimed` decision beyond the claim timeout is marked stale and can be retried through the normal resolve action. Saved `answered` choices are reused and are not sent to the provider again.
- Provider-return-before-persist remains an uncertain interval: if the process dies before MySQL stores the answer, retrying may duplicate the external request. Do not describe provider delivery as exactly once.

For a local restart acceptance check, use a disposable scripted run with a timed activity and a separate frozen decision batch containing one saved answer and one expired claim. Restart Django only, leave MySQL running, reopen the run, advance/resume it, and verify that timed work has one terminal outcome, saved answers keep their attempt count, and only the expired claim is reclaimed. Keep this manual process-restart check out of the regular test suite.

## Diagnose a run picker that appears inert

The picker loads a selected run through `GET /api/runs/<id>/`. Check that endpoint and `/api/health/` first. A stale schema now produces a visible migration error. If the schema is current but an old run still fails because its stored ruleset is incompatible, clear only disposable runs using the command above and create a fresh run. Keep the UI error visible; do not silently leave the previous selection looking like a successful selection.
