# React Manager Dashboard Integration Implementation Plan

> Successor disposition (2026-12-18): the dashboard-specific source schemas, status-source rules and view contract below are historical and superseded for current work by [manager-session-dashboard-operating-model.md](../docs/collaboration/manager-session-dashboard-operating-model.md) and its JIT. This includes the former 11-cell current register/7-cell queue contract, deriving owner status from the register, and the former Stages/Sessions content rules. Preserve this plan and all completed implementation history. Its visible-browser console-flash reproduction and final exact review/check handoff remain unresolved and are not covered by that supersession.

> For agentic workers: REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

Goal: Move the approved manager dashboard into the React application while preserving simulation playback, collaboration data, source freshness, and local-only boundaries.

Architecture: Keep the existing Python parser as the single owner of roadmap and coordination rules, and have it compose an allowlisted structured snapshot. A debug-only loopback Django GET endpoint serves that snapshot; focused React components render it alongside the existing simulation view. The App shell continues to own simulation state and its one playback scheduler. Retire the standalone HTML server after fixture and browser parity are demonstrated.

Tech Stack: Django 6.1, Python 3.13, React 19, Vite 8, Node built-in test runner, and a small DOM emulator for the mounted navigation test if required by the implementation.

Spec: The manager-approved outcome and scope below, refreshed against current main.

Execution Strategy: executing-plans - the snapshot, API and React work share one contract and must be implemented in dependency order; per-task subagent handoffs would repeatedly reconstruct tightly coupled state. Use fresh independent subagents for the exact-plan and final-diff reviews.

## Global Constraints

- Base for this refresh: main at c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231, PR #285. Before final validation, main advanced to `7000b3608ed8f6e8474d8d1ebc074d350917f2c6` with the unrelated Stage 6 housekeeping demand plan (#286); the dashboard implementation contracts and source findings below remain unchanged.
- Keep the Simulation view as the initial/default view and add a clearly labeled Dashboard link plus a return link.
- Keep all simulation state and the existing auto-advance scheduler in the mounted App shell. View selection must not stop or duplicate it.
- The Dashboard is read-only. It must not call POST endpoints, especially /advance/ or /resolve/, and must not create a simulation scheduler.
- Serve only allowlisted display fields through a Django GET endpoint enabled only when DEBUG is true and the caller address is loopback. Reject non-GET methods. Do not accept a caller-supplied coordination path or roadmap revision.
- Shared coordination files remain server-side. Never serialize raw session-card bodies, resource-ledger text, full local paths, credentials, or malformed source rows.
- Preserve current Stages and Sessions views, ordering, status rollups, manager queue, open design questions, source-freshness values, and visible warnings for unavailable or malformed inputs.
- Use the current 11-column work-slice register, current 7-column manager queue, and supported legacy 6-column manager-queue form. Do not infer progress from owner-card text or filenames.
- No simulation behavior, simulation state, migrations, tables, provider/model calls, or Run operations. Any test fixture must remain synthetic and must not contact providers or a live simulation API.
- Do not choose or add a console-suppression fix without reproducing the actual flash first. Do not describe an unobserved flash as fixed.
- Keep the plan active through the completing PR. Do not retire it in this slice.

## Current Source Findings

Source pin at initial refresh: main at c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231. Final candidate was merged with `7000b3608ed8f6e8474d8d1ebc074d350917f2c6`; inspection found only `.agents/plans/stage6-housekeeping-demand.md`, which does not change the dashboard source contracts or implementation scope.

- tools/roadmap_dashboard.py owns the roadmap, work-slice, session-roster, manager-queue, design-question, and resource snapshot parsers, plus status aggregation, HTML rendering, and the standalone HTTP server. canonical_roadmap() invokes Git for every render. The existing HTTP tests exercise the old HTML route. session_cards() reads card contents, although rendered session status is derived from the work-slice register and card filename matching.
- The current register schemas are checked in tools/roadmap_dashboard.py: work-slice rows have 11 cells; manager-queue rows have 7 cells, with a supported 6-cell legacy reader. Invalid work-slice rows are excluded and produce warning details. Those raw details must be reduced to safe line numbers and reason text in the JSON contract.
- The old HTML page shows stage/slice counts and details; session status, focus and freshness; the manager queue including next action, clearing condition and completed rows; open questions; source descriptions; local checkout paths; and resource-ledger text. The React response keeps the first four groups and freshness/warnings, while omitting local paths and resource-ledger contents.
- canonical_roadmap() honors SURVIVAL_DASHBOARD_ROADMAP_SOURCE=checkout for a local preview. The API must select fetched origin/main explicitly and must not inherit that preview mode from its environment or a request.
- config/urls.py routes Django API requests. world.middleware.SchemaMigrationGuardMiddleware currently checks the database schema on every route except /api/health/. A local dashboard read must work without a simulation database, so the exact dashboard path must be exempted from that database check and covered by a middleware unit test.
- config/settings.py defaults DEBUG to false. frontend/vite.config.js proxies /api to the local Django server and binds Vite to 127.0.0.1. No proxy change is needed for another /api path.
- frontend/src/App.jsx owns run selection, app state, simulation mutations, and playback effects. The auto-advance interval is an App-level useEffect, currently 450ms or 650ms, and the event-history playback interval is separate. Keep App mounted across view selection. frontend/src/main.jsx mounts App under StrictMode.
- frontend/package.json uses node --test, oxlint, and Vite build. It has no DOM test library or React Testing Library. If the mounted-app test requires one, add only jsdom as a dev dependency and use existing node:test, Vite SSR transformation, React act, and a fetch spy; do not add another test framework.
- Three tracked startup references still launch the standalone renderer and must be updated after parity: AGENTS.md, .agents/coordination/README.md, and .agents/docs/collaboration/shared-records-and-dashboard.md.

## Console-Flash Reproduction Gate

The symptom is not yet reproduced, so its cause and fix remain unknown.

- The initial live listener on 127.0.0.1:8876 was already owned; it was left untouched.
- In this worktree, a hidden Python server on 127.0.0.1:18876 returned HTTP 200 for 72 refresh requests. A separate pythonw-launched parent on 127.0.0.1:18877 returned HTTP 200 for 40 requests. Visible-window inventories after each burst showed no console window.
- Chrome automation could not select the Chrome window: its screenshot showed the Codex manager window, so no visible-browser reproduction was established. Temporary listeners were stopped.
- The old renderer calls current_resource_snapshot() for every request, so the 112 baseline requests caused the server to read the shared resources.md snapshot. The response body was not inspected or written. Do not use the old renderer again under this assignment's no-resource boundary; the refreshed snapshot must not read that file.
- Do not add CREATE_NO_WINDOW, startupinfo, or other speculative process flags. During the final local walkthrough, reproduce the current Git subprocess path through a visible browser and observe Windows windows during manual and periodic refresh. If still not reproducible, record the exact launch/request evidence, leave the process-launch code unchanged, and ask the manager for the known repro path before claiming this acceptance item.

## Structured Snapshot Contract

Expose one dictionary from tools/roadmap_dashboard.py through build_dashboard_snapshot(coordination_root=COORDINATION). The function calls canonical_roadmap(source="main") itself and accepts no request-controlled path or revision. Update canonical_roadmap with an explicit source argument so the endpoint always reads refs/remotes/origin/main even when SURVIVAL_DASHBOARD_ROADMAP_SOURCE=checkout; keep checkout preview only for the old local renderer during parity. It returns:

- generated_at: ISO timestamp.
- roadmap: available flag, nullable revision, safe source label, stage records, status counts, cross-stage slices, and safe source warnings. If unavailable, return no stage records and a warning; show an unknown-source state, never a successful zero-stage state.
- work_slices: available flag, stage status counts and safe warnings. If the shared register is unavailable, keep roadmap scope visible but mark slice counts unknown and return no inferred assignments.
- sessions: available flag, summary/counts, roster-ordered session labels/status/focus/stage/verified timestamp, warning flag and safe warning messages. If the roster or sessions directory is unavailable, return no session items, null freshness and an explicit unknown-status warning. Owner-card filenames are used only for server-side matching.
- manager_queue: available flag, status summary, allowlisted open queue fields (status, work item, why, next action, clears when), completed work item and verification time, source freshness, and safe warnings. If unavailable or invalid, return no trusted rows, null freshness and a needs-check state with a warning.
- design_questions: available flag, four display cells (details, question, consequence, recommendation) and source freshness/warnings. A valid empty table is available with no rows; a missing/unreadable file is unavailable with a warning.
- sources: fetched roadmap revision, generated time and shared-file modified times; no filesystem path.

The serializer must not return session-card body text, owner-card paths, raw invalid rows, resource-ledger data, arbitrary filesystem paths, or environment values. Convert parser errors to static warning codes and safe line numbers; never interpolate arbitrary row values or exception paths into warning text. Missing or invalid sources use the source-specific unavailable values above; they do not silently become valid empty data. The snapshot builder must not call current_resource_snapshot().

## Implementation Tasks

### Task 1: Extract and test the structured snapshot

Files:

- Modify tools/roadmap_dashboard.py.
- Modify tools/test_roadmap_dashboard.py.

Interfaces:

- Produce build_dashboard_snapshot(coordination_root=COORDINATION) -> dict with the Structured Snapshot Contract above.
- Preserve canonical_roadmap(), roadmap_records(), work_slice_records(), session_cards(), manager_queue(), and design_questions() as the source parsers; keep the existing fetched-main and legacy-queue semantics.
- Keep the HTML renderer as an adapter to the snapshot only until parity is demonstrated. Do not duplicate status rollups between the snapshot and renderer.

Steps:

- [x] Add snapshot tests using temporary coordination files and a pinned synthetic roadmap. Assert stage counts and completed grouping, cross-stage status, owner-card mismatch and unrostered warnings, session ordering/focus/freshness, 7-cell and legacy 6-cell manager queues, completed queue rows, and all open-question cells.
- [x] Add malformed and missing-source cases. Assert invalid rows are excluded and warnings remain visible while raw rows, private card-body markers, local paths, resource-ledger markers and secret markers do not appear anywhere in the snapshot serialization.
- [x] Preserve the existing canonical_roadmap test proving the fetched origin/main revision wins over a dirty checkout. Add a test proving API snapshot selection remains on fetched origin/main even when the checkout-preview environment variable is set.
- [x] Run python -m unittest tools.test_roadmap_dashboard. Expected: all existing parser tests and new snapshot tests pass.
- [x] Refactor the old renderer to consume the same snapshot and confirm its section text and status counts match the existing output for the same synthetic fixture. This is the parity bridge, not permission to expose old source-detail fields through JSON.

### Task 2: Add the guarded read-only Django endpoint

Files:

- Create world/dashboard_views.py.
- Create world/test_dashboard_api.py.
- Modify config/urls.py.
- Modify world/middleware.py.

Interface:

- GET /api/manager-dashboard/ returns JsonResponse(build_dashboard_snapshot()) with Cache-Control: no-store.
- The view returns 404 unless settings.DEBUG is true and request.META["REMOTE_ADDR"] parses as a loopback IP. Do not trust forwarded-address headers.
- The view accepts only GET. No query parameter selects a path, source, revision, or view.
- The schema guard bypass is exact to /api/manager-dashboard/ because this read-only collaboration endpoint does not depend on simulation tables or a running DB. All other routes retain the existing migration check.

Steps:

- [x] Add RequestFactory/SimpleTestCase coverage for loopback IPv4 and IPv6 success, non-loopback denial, DEBUG false denial, POST rejection, no-store header, parser warning propagation, and an allowlist sentinel test proving private card bodies, raw malformed rows, paths and resource-ledger contents never serialize.
- [x] Add a middleware unit test proving the exact dashboard path reaches the view without calling pending_migrations(), while an unrelated API path still checks migrations.
- [x] Resolve the configured URL in tests and invoke the view directly so the endpoint tests do not create a database or touch a simulation run.
- [x] Run the focused Python tests without a database: python -m unittest tools.test_roadmap_dashboard, plus the Django SimpleTestCase module with settings environment values supplied for import. Do not call worktree-bootstrap, create a test schema, contact providers, or use a shared resource.

### Task 3: Add the React dashboard and preserve playback

Files:

- Create frontend/src/dashboard/ManagerDashboard.jsx, StageDashboard.jsx, SessionDashboard.jsx, dashboardApi.js, and dashboard.css (split components further only if one has more than one responsibility).
- Modify frontend/src/App.jsx and frontend/src/index.css.
- Modify frontend/package.json and frontend/package-lock.json only if jsdom is needed for the mounted test.
- Create frontend/src/dashboard/managerDashboard.test.js.

Interfaces:

- App view state starts at simulation. The Dashboard link changes only the selected view; a Simulation link returns to the existing screen.
- ManagerDashboard performs GET /api/manager-dashboard/ once on mount and refreshes the dashboard snapshot every 30 seconds. It owns no simulation timer and issues no POST requests.
- StageDashboard and SessionDashboard render only the snapshot fields; they do not parse Markdown, read files, or infer statuses.

Steps:

- [x] Keep the existing App component and its playback hooks mounted while conditionally rendering the Simulation and Dashboard content. Do not move pulse(), playLock, or either existing simulation scheduler into a view component.
- [x] Implement separate Stages and Sessions views with the current status counts, slice details, roster order, manager queue, completed queue disclosure, open questions, freshness, unavailable-source states, and warning states.
- [x] Add semantic navigation with a visible Dashboard link, a Simulation return link, aria-current, keyboard focus styling, and a narrow-screen layout consistent with frontend/src/index.css.
- [x] Add a mounted App navigation test with a fake fetch response and interval spy. With a synthetic already-playing run, switch to Dashboard and manually fire the existing App interval: exactly one playback interval remains active and makes one expected /advance/ or /resolve/ request; navigation itself causes no mutation; dashboard polling is GET-only. Switch back and prove playback remains active. With a paused run, switch views and prove no simulation interval or mutation starts. The assertions must fail if App unmounts, playback is stopped, or a second simulation scheduler is installed.
- [x] Run frontend npm test, npm run lint, and npm run build from frontend.

### Task 4: Browser walkthrough, parity, and retire the standalone renderer

Files:

- Modify tools/roadmap_dashboard.py and tools/test_roadmap_dashboard.py.
- Modify AGENTS.md, .agents/coordination/README.md, and .agents/docs/collaboration/shared-records-and-dashboard.md.
- Remove the standalone HTTP renderer and server entrypoint after the synthetic snapshot parity bridge recorded above and the React browser walkthrough.

Steps:

- [x] Run Django and Vite on isolated loopback ports, with a schema-check bypass for the isolated WSGI host. Stub all simulation and provider API requests in the browser walkthrough; allow only the dashboard GET to reach Django. Do not create/select/advance a real run or contact a model/provider.
- [x] Verify Simulation is the initial view; open Dashboard; verify Stages and Sessions content, counts, queue, questions, freshness and malformed-source warnings; return to Simulation.
- [x] Observe the network log: dashboard navigation and polling issue no POST, /advance/, /resolve/, run-creation, or provider request.
- [x] Use the earlier exact synthetic legacy-renderer/snapshot parity proof as the migration bridge, retain snapshot parity tests, and verify the same displayed contracts in the React browser walkthrough against a synthetic coordination fixture. The old renderer was not invoked again because it reads resources.md. Check responsive rendering and keyboard navigation.
- [ ] Repeat the console-flash reproduction gate from the visible local browser path. The isolated walkthrough used a hidden local server and controlled browser, so it did not establish whether a terminal window appears on manual or scheduled refresh. Do not introduce a speculative process-launch change or claim this acceptance item is verified; route this precise missing reproduction path to the manager.
- [x] After the synthetic parity bridge and browser walkthrough passed, remove render_dashboard(), DashboardHandler, and the standalone --serve command. Keep only the shared parser and snapshot builder. Update the three startup references to point to the React dashboard and its actual local entrypoint.
- [x] Search the repository for roadmap_dashboard --serve and port 8876 references. Remaining matches are historical evidence in this plan.

### Task 5: Final verification and PR handoff

Steps:

- [ ] Run the focused Python tests, frontend node tests, frontend lint/build, and the local browser walkthrough on the final candidate.
- [ ] Do not provision a local database or helper: the assignment explicitly forbids resource use, and the standard worktree test helper starts a MySQL service. The hosted Django job must run the repository's full suite with --parallel 4 on its isolated CI database and pass on the exact PR head. Report the full-suite evidence as hosted CI, not a local pass.
- [ ] Review ADRs only if the implementation affects a durable domain/API contract; this operations-only endpoint adds no simulation-domain contract and no schema.
- [ ] Obtain a fresh independent read-only exact-head review. Fix findings, rerun relevant checks, freeze the candidate and repeat review.
- [ ] Publish one draft PR with an accurate title and description. The PR body must not contain head hashes or run IDs. Own both exact-head Django and Frontend checks through green; title/body-only edits skip test jobs in the current workflow.
- [ ] Mark ready and hand off URL, exact base/head, review result, focused/local results, hosted check links, limitations, and confirmation that no simulation run/provider/model/resource was used.

### Manager review correction: cross-stage status badges

- Finding: the manager's review of PR #287 reported that cross-stage slices omitted the status badge shown on ordinary stage slices. This hid active, pending, blocked, and done state despite the snapshot carrying each status.
- [x] Render each shared operational slice's status with the existing dashboard badge and status-label mapping.
- [x] Add a focused component test for active, pending, blocked, and done. The new test failed against the prior component because it rendered no status badge, then passed after the fix.
- [x] Rerun frontend tests, lint, and production build after the correction (21 tests passed; lint/build passed).
- [ ] Obtain a fresh independent review of the corrected exact head and rerun hosted checks through green before handoff. The earlier review and hosted run apply only to the initial PR head. Keep PR metadata accurate as work changes and do not merge.

## Acceptance

- Simulation remains the initial view and has a clear Dashboard entry and return link.
- Existing app-level playback continues across view changes at one cadence; paused playback remains paused; Dashboard adds no second simulation scheduler and issues no mutation requests.
- The structured endpoint uses fetched origin/main and current shared records, preserves stage/session/queue/question behavior and freshness, and shows missing/malformed-source warnings.
- Only allowlisted display data is serialized. The endpoint is GET-only, debug-only and loopback-only, and works without the simulation database.
- React reads structured JSON; the browser never parses Markdown or accesses the shared filesystem.
- The standalone HTML renderer and server are removed only after fixture and browser parity.
- No simulation state, time, persistence, schema, provider/model, or Run behavior changes.
- No visible terminal window appears during actual manual and scheduled dashboard refresh, with the cause/fix supported by observed reproduction. If it remains unobserved, report it as unresolved and do not claim this acceptance item.
- Focused checks, browser walkthrough, exact-head review, and required hosted checks pass.

## Review Focus

- Network boundary: only loopback DEBUG GET returns data; forwarded headers, non-loopback clients, production mode, POST, and caller-controlled file paths cannot expose coordination data. Covered by world/test_dashboard_api.py.
- Data custody: raw card bodies, malformed rows, local paths, resource-ledger contents and credentials never serialize while source and warning freshness remains visible. Covered by tools/test_roadmap_dashboard.py and endpoint allowlist tests.
- Playback boundary: selecting Dashboard cannot unmount App, clear playing state, stop or duplicate the existing interval, or send a mutation request. Covered by the mounted App request/interval-spy test.
- Parser parity: current and legacy manager-queue schemas, malformed register warnings, status rollups, roster order, completed rows and open questions retain the same displayed meaning. Covered by snapshot fixture tests and local browser walkthrough.
- Console behavior: test the actually observed process path and visible-window outcome. No process-creation flag is justified by the current unobserved baseline.
