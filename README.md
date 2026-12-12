# Survival Simulator v2

The active application is v2, built on SimPy, Django, MySQL and React. V1 remains in Git history; old runs are not a compatibility target. The [v2 roadmap](docs/v2/roadmap.md) sequences work, the [feature map](docs/v2/feature-map.md) tracks retained capabilities, and [simulation invariants](docs/v2/simulation-invariants.md) define behavior every change must protect.

## Local development

This is an unauthenticated local development application. Keep both web services bound to loopback. Do not expose them to a LAN or the public internet.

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

The bootstrap starts at Day 1 00:00 and hands the seeded world to the live simulation at 18:00. See the roadmap and feature map for current scope and evidence. The server-side prototype is not production-ready: endpoints have no authentication and several state-changing routes are CSRF-exempt. Those risks are acceptable only while bound to loopback for local iteration.
