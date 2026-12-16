# Stage 7 slice: Bounded recorded run-event history

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` or `subagent-driven-development` to implement this plan task-by-task.

**Goal:** Let operators page backward through a run's recorded world events with bounded reads while preserving the existing live run-detail response and its event semantics.

**Architecture:** Add a read-only run-scoped event-page endpoint that orders by the persisted unique `(run, sequence)` key and fetches at most `limit + 1` rows to determine whether an older page exists. Add an explicit “Load older events” control to the existing event list; do not reuse the current Play/Pause control, which advances the simulation. Keep the current `run-detail` and `person-detail` shapes unchanged. This is an enabling history feed, not historical state reconstruction, map playback, or person-specific history.

**Tech Stack:** Django view, ORM queryset slicing, existing `WorldEvent` sequence and JSON payload, React run detail UI.

**Spec:** Stage 7 in `.agents/roadmaps/version-two/roadmap.md`; invariants 7, 9, 10, 11 and 13 in `docs/v2/simulation-invariants.md`; event/history dispositions in `.agents/roadmaps/version-two/feature-map.md`.

**Execution Strategy:** `manual` (the endpoint, UI and contract tests are one additive slice with a narrow interface).

## Global Constraints

- Read-only: no world state, simulation time, event, decision, replay, or database schema mutation.
- Preserve the exact existing `run-detail` and `person-detail` payload shapes and the meaning/order of their fields.
- Filter every query by the selected run; a cursor is a sequence boundary, not authority to access another run.
- Use only persisted `WorldEvent` facts. Do not synthesize arrival, movement, plan completion, or personal knowledge from current snapshots.
- Return the current public run-event projection: sequence, logical time/clock, kind, actor codes, location, causal links and payload; omit `people_ahead` from `meal_seat_queue_joined` payloads just as run detail currently does.
- Bound rows per request. Do not silently truncate an event payload or call a count query to decide whether another page exists.
- Keep the existing run-detail event shape and the frontend's current “Play/Pause” live simulation control unchanged.
- Do not touch `world/services.py`, engine behavior, models, migrations, Stage 1 worktrees/runs/databases, or Stage 3 evidence/controller.
- No provider/model calls or persistent simulation runs. Before API tests, provision only this worktree's verified isolated Compose database with `tools/run.py worktree-setup --apply`. Its MySQL user cannot create a separate Django test schema. For this local run only, use a process-local wrapper around Django's test command that first validates the environment marker with `_load_verified_environment`, builds the child environment with `_managed_environment`, and launches a clean Python process from that environment. Before patching test setup, fail closed unless Django's resolved host, port, database name and user match the generated `.env` and `SELECT DATABASE()` returns that same database. The wrapper sets `TEST.NAME` to that exact generated name and makes `_create_test_db` return it without issuing `CREATE DATABASE`; invoke the standard Django test runner with `--keepdb` so it cannot drop/recreate the isolated DB. The DB starts schema-current and empty; `TestCase` fixtures must roll back, and the focused suite must leave no test rows behind. Do not add the wrapper to the repository or print credentials. After validation, inspect and remove only this exact worktree Compose project with `tools/run.py worktree-remove --check --worktree-root "C:\Users\hbart\.codex\worktrees\stage7-event-history\survival-simulator"` and `tools/run.py worktree-remove --apply --worktree-root "C:\Users\hbart\.codex\worktrees\stage7-event-history\survival-simulator"`; verify the project and its volume are gone. Never connect to the main checkout's database or another worktree's resources.

## Current code evidence and source seams

- `world.services.serialize_run` currently exposes the newest 150 `WorldEvent` rows in ascending sequence order and reports the total event count. It intentionally omits `people_ahead` from seat-queue event payloads.
- `world.services.serialize_person` returns unbounded decisions, activities, owner evidence and actor events. Person-history pagination is outside this slice and needs its own source/privacy/ordering JIT.
- `WorldEvent` has a per-run unique `(run, sequence)` constraint and an index beginning with `(run, simulation_time, sequence)`. Do not add or change an index in this slice.
- `config/urls.py` registers the API routes; `world/views.py` contains the current run/person endpoints. New endpoint code should live in a focused `world/history_views.py` module so it does not edit `world/services.py`.
- The React “Play/Pause” button calls simulation advance. The “Recent events” feed currently renders up to the 150 items embedded in run detail.
- Stage 3's reviewed route-baseline controller depends on existing run-detail fields and its `{sequence, kind}` event list. Its owner confirmed an additive endpoint is compatible; do not change those fields or event counts.

## Endpoint contract

`GET /api/runs/<run_id>/events/?limit=<n>&before_sequence=<s>`

- `limit` defaults to 50 and accepts integers from 1 through 100; malformed, zero, negative or above-maximum values return HTTP 400 with the existing API error shape.
- `before_sequence` is optional and must be a positive integer. When supplied, return events with `sequence < before_sequence`. When absent, return the newest page.
- Query at most `limit + 1` rows, descending by sequence, then return the selected page in ascending sequence order. `has_older` is true only when the extra row exists. `next_before_sequence` is the first returned sequence only when `has_older` is true; otherwise it is null.
- Response keys: `events`, `has_older`, `next_before_sequence`, `limit`. Each event must match the existing run-detail event object shape and its redaction rule.
- A missing run returns HTTP 404. The endpoint never updates the run or reads `DecisionRequest.packet`, provider evidence, or owner-only `Evidence` rows.

## Files and ownership

- Add `.agents/plans/version-two/07c1-bounded-run-event-history.md` (this JIT).
- Add `world/history_views.py` for query validation, run-scoped pagination, and the event page projection.
- Add one route in `config/urls.py`.
- Add focused API tests in `world/test_history_api.py` (or a new test module named by local convention).
- Update `frontend/src/App.jsx` to request and append older event pages without changing simulation controls.
- Do not edit `world/services.py`; do not edit the shared roadmap/feature map until coordinated with the Stage 1 owner. If the final implementation changes a documented disposition, prepare a separate coordinated docs update.

## Acceptance and tests

- Valid default/latest and cursor pages return events in ascending sequence, with exclusive cursor behavior and no duplicate boundary rows when pages are concatenated.
- Requests for a nonexistent run return 404; malformed cursor/limit requests return 400.
- A page never returns more than the configured maximum; a trace with more than two pages proves `has_older` and `next_before_sequence` advance until the last page.
- Capture the endpoint's SQL and prove the `WorldEvent` select has a database `LIMIT` of `limit + 1`; prove page existence does not issue an unbounded `COUNT(*)` query. This must fail if the view is mutated to fetch all run events and truncate in Python.
- Interleaved events from a second run never appear in the selected run's page.
- Event objects match the existing run-detail contract, including the seat-queue payload redaction. No packet, provider-attempt evidence or person-owned evidence appears in the response.
- The frontend starts with the existing latest events, loads one older bounded page on explicit request, appends without duplicates, handles a run change by resetting page state, and leaves live simulation Play/Pause behavior unchanged.
- Mutation proof: remove run scoping or change the exclusive cursor predicate and show the focused negative/cursor test fails; restore and rerun.
- Run focused API tests with the verified isolated-worktree wrapper, frontend lint/build and `git diff --check`; do not run the full local gate. No simulation runs, shared DBs, provider calls, or changes to other worktrees.

## Review focus

- Run scoping and cursor exclusivity; query remains bounded in SQL, not only in response serialization.
- Deterministic event ordering and no gap/duplicate at page boundaries.
- Compatibility of existing run-detail consumers, especially Stage 3's controller.
- Payload parity and existing privacy redaction; no owner-only decision/knowledge records.
- UI names the action as loading older recorded events and does not imply simulated time or world state is moving.
- No unsupported claim of full historical playback, complete person history, or measured performance improvement.

## JIT gates and sequence

1. Independently review this plan against current main, API/test patterns, Stage 1 active files and the Stage 3 controller. Resolve actionable findings before source edits.
2. Add failing API contract tests and prove run-scope/cursor mutations fail.
3. Implement only the new endpoint, focused route, tests and older-event UI affordance described above.
4. Validate via Django `TestCase` using the plan's process-local wrapper after its marker, resolved-connection and `SELECT DATABASE()` checks; target this worktree DB without database create/drop privileges, and run with `--keepdb`. Verify the test suite leaves no fixture rows behind. Run `tools/run.py worktree-remove --check --worktree-root "C:\Users\hbart\.codex\worktrees\stage7-event-history\survival-simulator"`, inspect its ownership report, then run `tools/run.py worktree-remove --apply --worktree-root "C:\Users\hbart\.codex\worktrees\stage7-event-history\survival-simulator"`; verify that exact isolated service and volume are gone. Review the exact diff and confirm no run/provider/shared DB resources were touched.
5. Request fresh exact-head independent review, publish a focused draft PR to main, and merge only after review PASS and all configured checks pass. Coordinate final roadmap/feature-map updates with the Stage 1 owner.
6. After integration, write a fresh JIT for the next Stage 7 slice. Do not expand this plan into person history, playback reconstruction, decision-loop alerts, snapshots/deltas, workers or performance architecture.

## Coordination

- Base: `main@86328c1217220affc8094aeba3e0f1a9e59e2bfc` (includes Stage 2 PRs #127 and #128; their code/schema and docs changes do not alter the event model/projection, route table or frontend event feed).
- Worktree: `C:\Users\hbart\.codex\worktrees\stage7-event-history\survival-simulator`.
- Branch: `codex/stage7-bounded-event-history`.
- Stage 1 owner confirmed there are no planned edits to `config/urls.py` or `frontend/src/App.jsx`; its run-window work is in engine/service/model paths. Keep this slice out of those files and coordinate any future endpoint or UI expansion first.
- Stage 3 owner confirmed the new endpoint is compatible if run-detail remains unchanged. No Stage 3 source, controller, DB or run will be touched.
- Stage 2 PR #127's code/schema and PR #128's roadmap/feature-map docs are integrated at the current base. Their source changes do not touch `WorldEvent`, `config/urls.py` or the frontend event feed; the Stage 2 docs PR has settled, and this branch still makes no shared roadmap/feature-map edits.
