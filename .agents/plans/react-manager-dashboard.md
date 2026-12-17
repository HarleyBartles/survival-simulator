# React manager dashboard integration

Status: queued implementation plan. This is a local collaboration and simulation-operations view, not a simulation feature or a roadmap stage gate.

## User-approved outcome

The manager dashboard is now a central way to monitor the simulation and active sessions. Move it into the React application behind a clearly labeled Dashboard link in the simulation header. Keep the simulation screen as the default view; give the dashboard its own view and a clear return link.

## Source findings at plan origin

Source pin: `main@21892da2cc1ef2cdd6dcc5edadbb4a3e9cdcadd5` (PR #277 merged).

- `tools/roadmap_dashboard.py` serves a standalone HTML page on loopback port 8876. It has Stages and Sessions views, a 30-second refresh, manager queue and design-question panels, session freshness, parser warnings, and a local checkout preview.
- The same script reads the locally fetched `origin/main` roadmap plus shared coordination files under `SURVIVAL_COORDINATION_ROOT` (default `Z:/_agent-scratch/survival-simulator/roadmap-coordination`). It combines parsing, snapshot assembly, HTML rendering, and the HTTP server.
- Each normal page request calls `canonical_roadmap()`, which invokes Git subprocesses to identify `origin/main` and read the roadmap. Console windows appearing during Windows refresh are consistent with these child processes launched from a windowless Python server, but that cause has not yet been reproduced conclusively. Verify it and remove visible child windows in this slice.
- The simulation UI is React/Vite: `frontend/src/App.jsx` owns the top navigation and simulation page; `frontend/src/main.jsx` mounts it; `frontend/vite.config.js` proxies `/api` to the local Django server. There is no client router dependency today.
- `config/urls.py` exposes the local simulation API. The existing frontend should remain the place that renders the user-facing dashboard; it should not parse Markdown or read coordination files from the browser.

## Goal

Provide an integrated React dashboard backed by one read-only local data source, with the current stage, session, manager-queue, and open-question behavior preserved. Keep private coordination data local, avoid creating a second dashboard renderer, and eliminate the refresh-time console flash.

## Scope and boundaries

- Build a structured snapshot from the existing dashboard parser; do not duplicate status rules in JavaScript.
- Serve the snapshot through a read-only local Django endpoint already reachable through Vite's `/api` proxy. It must be disabled outside local development and accept only loopback requests. Return only allowlisted display fields; never expose raw owner-card bodies, resource-ledger contents, credentials, or arbitrary filesystem paths.
- Render the Stages and Sessions dashboard as separate React components and add a Dashboard navigation link to the simulation header. Keep playback state and scheduling at the persistent application-shell level: navigating to Dashboard must not stop a run that is already playing. The Dashboard view is read-only and must not start or duplicate simulation `/advance/` or `/resolve/` calls.
- Keep the fetched `origin/main` roadmap source, shared-register freshness, warning behavior, roster order, and 30-second refresh. Preserve useful responsive and keyboard-accessible behavior.
- Reproduce the console flash before attributing it to Git. On Windows, ensure the final local path does not show console windows during manual or periodic refresh.
- Retire the standalone HTML dashboard server only after parity is demonstrated. Do not leave two independently maintained HTML/React dashboards.
- No simulation behavior, state, migrations, database tables, provider/model calls, or Run operations.

## Likely files and ownership

- `tools/roadmap_dashboard.py`: retain the standalone utility only during parity; separate data snapshot assembly from HTML rendering so the parser and warnings have one owner.
- `config/urls.py` and a focused dashboard view module: expose the loopback-only, read-only JSON endpoint. Keep the endpoint out of production and reject non-loopback access.
- `frontend/src/main.jsx`, `frontend/src/App.jsx`, and new focused dashboard components/styles: add the route/view switch and navigation without turning `App.jsx` into a second monolith.
- `tools/test_roadmap_dashboard.py` and focused Django API tests: cover snapshot contents, malformed-source warnings, access denial, and that private source text is not returned.
- `frontend/src` tests: cover visible status and navigation behavior using the existing test stack; do not add a test framework unless the implementation demonstrates the need.

## Implementation sequence

1. Refresh this plan against exact current `main`, current UI/API settings, and current shared coordination format. Reproduce the console flash and identify its actual process path before choosing its fix.
2. Extract a typed/structured dashboard snapshot builder from the standalone renderer. Preserve the existing parser tests and add observable snapshot assertions for the stage/session/manager/question data and warnings.
3. Add the read-only local endpoint. Verify that it uses the shared coordination-root override, reads fetched `origin/main`, rejects non-loopback or non-development access, and serializes only allowlisted dashboard fields.
4. Add the React dashboard view and top navigation. Preserve the existing Stages/Sessions distinction, status counts, manager queue, design questions, freshness and warning states. Keep the playback scheduler and its single mutation-request owner above view selection so an already-playing run continues at its existing cadence while Dashboard is open. A paused run stays paused. The Dashboard itself sends no simulation mutation requests; returning to the Simulation view renders the latest authoritative state without restarting or duplicating playback.
5. Validate with the existing dashboard tests, endpoint tests, frontend tests/lint/build, and local browser walkthrough. Add a focused mounted-app navigation test with a request spy: while already playing, switch to Dashboard and show that existing playback continues with no extra `/advance/` or `/resolve/` request attributable to navigation; when paused, switching views must not start playback. The test must fail if view selection pauses the shared scheduler or adds a second scheduler. Refresh manually and wait through one automatic refresh while observing that no console window appears. Compare each current dashboard section against the old output before retiring the standalone HTML server.
6. Run the full Django suite with `--parallel 4` if Django code changed. Obtain a fresh independent exact-head review, publish a draft PR, mark it ready when complete, and own hosted-check fixes through green exact-head Django and Frontend results before handoff.

## Acceptance

- The simulation UI has a clear Dashboard link; opening it shows the integrated React view and a clear link back.
- Switching views preserves the user's existing playback state: an already-playing run keeps progressing at one cadence, and a paused run remains paused.
- Current Stages and Sessions data and manager panels remain correct, including stale/invalid-source warnings and source freshness.
- The browser reads structured JSON only; it does not parse Markdown or access the shared filesystem.
- The local endpoint cannot be used to read coordination data outside the local development/loopback boundary and does not return raw private source files.
- No visible terminal window appears during manual or scheduled dashboard refresh.
- The standalone HTML page is removed after parity; there is one user-facing dashboard implementation.
- Focused tests, local app/browser checks, full Django `--parallel 4` when applicable, independent review, and hosted checks pass on the final PR head.

## Review focus

Check that local-only exposure is enforced server-side, dashboard freshness and parser warnings are not hidden, and navigation does not pause or duplicate application-level playback. Confirm the Windows refresh behavior is tested from observed evidence rather than an assumed cause, and the old renderer is not left as a competing implementation.
