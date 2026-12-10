# Local simulation schema and run lifecycle

Use this runbook whenever starting the local v2 app after pulling code, changing Django models or migrations, debugging run creation or selection, or refreshing data after a schema or ruleset change.

## Start or refresh the app

1. From the repository root, inspect pending migrations with `python manage.py showmigrations --plan`.
2. Apply them with `python manage.py migrate` before starting or using the API.
3. Restart the Django process after applying migrations. The API health endpoint must return `schema: current`:

   ```powershell
   Invoke-RestMethod http://127.0.0.1:8011/api/health/
   ```

4. Start or refresh the React dev server, then verify run listing and run detail through the UI. Django derives schema readiness from the migration graph and refuses application routes with HTTP 503 plus pending migration names if the schema is behind. `/api/health/` remains available to explain readiness; do not work around the guard or introduce a second handwritten schema-version constant.

The local Django development server auto-reloads when Python source changes. Do not edit live application code while a user is actively advancing a run unless the interruption is coordinated: an in-flight UI request can fail with a Vite proxy 502 while Django restarts, even though the saved boundary remains intact. Finish or pause interactive run inspection first, or use an isolated server and database.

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
- A `claimed` decision younger than the configured real-time lease is still treated as owned by a potentially live provider request. The UI reports its age and does not advance the simulation while it is unresolved.
- A `claimed` decision beyond the lease is marked stale and can be retried through the normal resolve action. Saved `answered` choices are reused and are not sent to the provider again.
- Provider-return-before-persist remains an uncertain interval: if the process dies before MySQL stores the answer, retrying may duplicate the external request. Do not describe provider delivery as exactly once.

For a local restart acceptance check, use a disposable scripted run with a timed activity and a separate frozen decision batch containing one saved answer and one expired claim. Restart Django only, leave MySQL running, reopen the run, advance/resume it, and verify that timed work has one terminal outcome, saved answers keep their attempt count, and only the expired claim is reclaimed. Keep this manual process-restart check out of the regular test suite.

## Diagnose a run picker that appears inert

The picker loads a selected run through `GET /api/runs/<id>/`. Check that endpoint and `/api/health/` first. A stale schema now produces a visible migration error. If the schema is current but an old run still fails because its stored ruleset is incompatible, clear only disposable runs using the command above and create a fresh run. Keep the UI error visible; do not silently leave the previous selection looking like a successful selection.
