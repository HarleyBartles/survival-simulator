# Stage 7 slice: Read-only recorded-event feed playback

**Goal:** Let an operator step through and auto-play a frozen window of persisted run events in sequence, without advancing the simulation or presenting the current map/person state as historical state.

**Base:** `origin/main@39914209ea727eba183f6636b5edc72b82b00924` (includes Stage 7 bounded run-event history PR #129, bounded person-history PR #132, offline constructed decision-loop study PR #141 and roadmap/feature-map closeout PR #142, Stage 3 d1 profile integration PR #143, and Stage 2 staff-room offer expiry PR #146).

**Design:** [Decision-loop observability study](../../research/version-two/decision-loop-observability.md) is adjacent evidence; this JIT is a narrow UI playback slice under [roadmap Stage 7](../../roadmaps/version-two/roadmap.md) and [simulation invariants](../../../docs/v2/simulation-invariants.md), especially invariant 13.

## Current source evidence

- `world.models.WorldEvent` persists a unique per-run `sequence`, `simulation_time`, `kind`, `actors`, optional `location`, causal links and a JSON payload. Event sequence is the stable order, including when several events share one logical time. Stage 2 PR #146 adds a staff-room-offer expiry event using the same persisted event shape; it does not change the event-read API or frontend contract.
- `world.services.serialize_run` includes only the newest 150 events in ascending sequence order. `world.history_views.run_event_history` is read-only and pages older persisted events by `before_sequence`, with a maximum page size of 100. It returns an existing bounded public projection; this slice adds no endpoint or payload fields.
- `frontend/src/App.jsx` currently displays a bounded visible segment of that history and can load older pages. The event rows show event kind/time/actors/location and selected safe reason/causal fields. They do not show arbitrary event payload fields. Stage 3 PR #143 changes only provider configuration/catalog/readiness/diagnostics and its documentation/tests; the event API and these UI contracts are unchanged.
- The current header `Play` calls the live pulse path, which invokes `/advance/` or `/resolve/`; `Pause playback` is also live simulation auto-advance. There is no historical playback control. Run detail and the map/person panel represent current persisted state.
- The engine records discrete arrivals such as `person_arrived` with the actual arrival time and location. Event history is not a complete historical world snapshot: it does not establish a full map/person state at every time, and a planned route is not an observed arrival. Do not derive a historical map position, continuous path or missing event from current `Person`/`Activity` rows.
- The frontend currently has Node's built-in `node:test` pattern in `frontend/src/floorUtils.test.js`; `frontend/package.json` has lint/build scripts but no test script. Use this existing test mechanism without adding a test framework.
- Coordination as of implementation start: Stage 1 reports no active/planned edits to `frontend/src/App.jsx`, `frontend/src/index.css` or frontend tests; Stage 2 reports backend-only edits and no planned `index.css` or frontend-test changes; Stage 3 confirmed its source slice is limited to settings/provider catalog/readiness/diagnostics, backend tests, `.env.example` and docs, with no frontend files. Recheck cards/owners before any later source overlap or shared-doc update.

## Intended behavior

1. Add a clearly labeled **recorded event playback** control within the causal-history panel. It steps through only the already-loaded event window, ordered by persisted `sequence`; it never fetches pages by itself.
2. Provide previous/next event stepping and auto-play/pause. Auto-play advances one event at a fixed wall-clock interval; it does not interpolate simulation time, call a simulation endpoint, or loop at the end.
3. At playback start, freeze the loaded event window and its ending sequence. Show the frozen sequence range and count. Events appended by later live advances or pages loaded afterward do not silently join the active playback; the operator may start a new playback window to include them.
4. Show the selected recorded event's existing safe summary and its persisted sequence/time. Keep the current map and person panel visibly identified as current state. Say when older events exist outside the loaded window. Do not claim to replay or reconstruct the world state.
5. Rename the existing live `Play`/`Pause playback` labels to **Auto-advance simulation** / **Pause auto-advance**, preserving its current requests and behavior, so it cannot be confused with recorded-event playback.
6. Playback controls and window state reset when the selected run changes. Empty and one-event windows have correct disabled/end states. Same-time events follow sequence order.

## Scope and non-goals

Likely files: `frontend/src/App.jsx`, `frontend/src/index.css`, `frontend/src/eventPlayback.js`, `frontend/src/eventPlayback.test.js`, and optionally the frontend `test` script in `frontend/package.json` if it directly invokes Node's built-in test runner.

- No Django, API, model, schema, event-payload, engine, decision, or simulation-time changes.
- No database, worktree DB, saved run, provider, model, Ollama, Docker or shared inference resource access.
- No historical map/person reconstruction, route interpolation, prediction, event backfill, owner-knowledge replay, replay fork, retry, pause/resume of the simulation, or automatic API pagination.
- Do not expose raw event payloads, private owner evidence, person needs, or hidden state in the playback view.
- Keep the existing live run controls operationally identical; only relabel the live auto-advance controls.
- Do not change the Stage 8 hotel-day gate or claim that event-feed playback proves recovery/replay correctness.

## Test and evidence plan

- Add pure helpers for copying/freezing the loaded sequence window and advancing a selected sequence without wraparound. Test empty/singleton windows, multiple same-time events, nonconsecutive sequence values, end behavior, and exclusion of later events from a frozen window.
- Prove the sequence/window tests can fail: temporarily make snapshot creation return the source array (or otherwise admit an appended event into the captured window), and separately change the step logic to wrap; run the focused Node test and confirm each corresponding assertion fails, then restore the code.
- Use a mocked API/browser smoke check with constructed event responses to verify the playback buttons change the selected event, show the snapshot boundary, leave the map/current person state unchanged, disable play for empty and singleton windows, and make no `/advance/`, `/resolve/`, `/pause/` or `/resume/` request. Keep the smoke fixture visibly synthetic and use no Django DB or provider.
- Run the focused Node tests, `npm run lint`, `npm run build`, and `git diff --check`. Do not run the repository full gate locally; the pre-commit hook owns it.
- Preserve a short scratch evidence note with base/head, exact mock request log, commands and results. Do not commit generated test receipts.

## JIT sequence and gates

1. Obtain fresh independent exact-plan review against this base; fix all actionable findings before implementation.
2. Recheck the Stage 1/2/3 coordination cards and exact frontend ownership. If a planned source change overlaps `App.jsx`, `index.css` or frontend tests, agree the merge order before editing.
3. Implement the pure snapshot/step helpers and falsifiable tests first, then the UI controls and explicit current-state/event-history labels. Do not add backend or historical-state reconstruction.
4. Run the targeted mutation proofs, frontend checks and mocked browser smoke. Verify the mock request log contains only the existing read requests needed to load the screen, with no simulation mutation endpoint from recorded-event playback.
5. Refresh from the latest `origin/main`, update the base in this JIT and repeat exact review if upstream changes affect the UI/API contract. Obtain a fresh independent exact-head review, publish a focused draft PR to `main`, and merge only after review and required checks are green.
6. After merge, make a separate coordinated roadmap/feature-map status update if the evidence changes Stage 7 disposition. Then write a new JIT for the next Stage 7 item; do not fold alert policy, performance architecture or restart/recovery into this slice.

## Acceptance

- Recorded-event stepping uses only the frozen, currently loaded event sequence and stops at both ends without wrapping.
- Auto-play visits saved events by sequence at a wall-clock pace without altering simulation time or world state.
- The playback summary shows only existing public event fields; it does not label plans as observed movement or infer a missing arrival.
- Current map/person state is not presented as historical state; incomplete earlier history is disclosed.
- Run changes reset the playback window and cursor.
- The mocked browser request log contains no simulation advance/resolve/pause/resume call caused by event playback.
- Negative mutation proofs fail when snapshot isolation or wraparound protection is removed, and all mutations are restored.
- Focused tests, lint, build, diff-check, and fresh independent review pass; no DB/run/provider resource is accessed.
