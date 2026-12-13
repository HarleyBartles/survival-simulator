# Survival Simulator v2

The active application is v2, built on SimPy, Django, MySQL and React. V1 remains in Git history; old runs are not a compatibility target. The [v2 roadmap](docs/v2/roadmap.md) sequences work, the [feature map](docs/v2/feature-map.md) tracks retained capabilities, and [simulation invariants](docs/v2/simulation-invariants.md) define behavior every change must protect.

## Local development

This is an unauthenticated local development application. Keep both web services bound to loopback. Do not expose them to a LAN or the public internet.

The standard single-checkout setup below is unchanged. New linked worktrees can use the repository command bus (`tools/run.py`) to create a private Python environment, fresh ignored `.env`, isolated MySQL Compose project and migrations. Once the generic Marketplace worktree helper's lifecycle hooks are available, it invokes these capabilities during create/remove; provider credentials are deliberately not copied from another checkout.

1. Create an environment file and replace every placeholder with local values:

   ```powershell
   Copy-Item .env.example .env
   ```

   For the default hosted fallback route, set `JEV_ROUTE=openrouter` and provide `OPENROUTER_API_KEY` in `.env`. You can instead select `JEV_ROUTE=typesafe` with `TYPESAFE_API_KEY`, or use `JEV_API_KEY` for the selected route. Keep credentials in the ignored local `.env` file; never commit or paste them into the UI. Before a real run, check `http://127.0.0.1:8011/api/decision-providers/` and confirm `fallback_ready` is `true`.

2. Create a Python environment and install the pinned requirements:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

3. Start the loopback-bound MySQL service and apply migrations:

   ```powershell
   docker compose up -d
   .\.venv\Scripts\python.exe manage.py migrate
   ```

   Confirm `http://127.0.0.1:8011/api/health/` reports `schema: current`. The API refuses requests while migrations are pending. For disposable run cleanup after an incompatible v2 schema or ruleset change, see the [local simulation operations runbook](.agents/runbooks/local-simulation-schema-and-runs.md).

4. Start Django in one terminal:

   ```powershell
   .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8011
   ```

5. Start React/Vite in another terminal and open `http://127.0.0.1:5175`:

   ```powershell
   Set-Location frontend
   npm ci
   npm run dev
   ```

   The Vite API proxy defaults to `http://127.0.0.1:8011`. To use a separate local API, set `VITE_API_TARGET` before starting Vite, for example:

   ```powershell
   $env:VITE_API_TARGET = 'http://127.0.0.1:8012'
   npm run dev -- --host 127.0.0.1 --port 5174
   ```

### Linked worktrees

From a newly created linked worktree, the repo-owned setup can also be run directly:

```powershell
python tools/run.py install-deps --apply
python tools/run.py worktree-setup --apply
```

Setup generates a fresh Django secret and database passwords, leaves all hosted-provider keys blank, chooses loopback ports for MySQL, Django and Vite, starts only that worktree's Compose database, and applies migrations. Read the generated `.env` for `DJANGO_PORT` and `VITE_PORT`; Django can be started with:

```powershell
$djangoPort = (Select-String '^DJANGO_PORT=' .env).Line.Split('=')[1]
.\.venv\Scripts\python.exe manage.py runserver "127.0.0.1:$djangoPort"
```

Then run `npm run dev` from `frontend/`; Vite reads the repository `.env` for its port and API proxy. To inspect and then remove only the verified Compose resources for this registered worktree:

```powershell
python tools/run.py worktree-remove --check --worktree-root (Get-Location).Path
python tools/run.py worktree-remove --apply --worktree-root (Get-Location).Path
```

Until the Marketplace lifecycle-hook update is installed, run the cleanup check and apply commands above before removing this Git worktree with the helper. Once that update is installed, the helper runs both capabilities after its dirty-worktree and Git-lock preflight, then removes the Git worktree. Do not manually delete `.worktree-local.json` or edit the generated identity values to change cleanup ownership.

The bootstrap starts at Day 1 00:00 and hands the seeded world to the live simulation at 18:00. See the roadmap and feature map for current scope and evidence. The server-side prototype is not production-ready: endpoints have no authentication and several state-changing routes are CSRF-exempt. Those risks are acceptable only while bound to loopback for local iteration.
