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

## Diagnose a run picker that appears inert

The picker loads a selected run through `GET /api/runs/<id>/`. Check that endpoint and `/api/health/` first. A stale schema now produces a visible migration error. If the schema is current but an old run still fails because its stored ruleset is incompatible, clear only disposable runs using the command above and create a fresh run. Keep the UI error visible; do not silently leave the previous selection looking like a successful selection.
