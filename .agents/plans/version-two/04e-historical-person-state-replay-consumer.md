# Stage 4 JIT: historical person state at a replay cursor

Status: implementation JIT for exact-main review. No source implementation is authorized until this plan passes fresh owner-owned GPT-6 Luna/medium review.

Exact source base: `main@3cf03e8c879f1d65698575965f2635a2544c70de`, equal to `origin/main` at this refresh.

Refresh note: PR #257 adds manager-queue columns and parser compatibility in the coordination guide, manager-loop skill, dashboard renderer and dashboard tests. It does not change the Stage 7 person-state endpoint, recorded-event cursor, frontend playback path, or the source-linked history contract used here.

## Goal

Let an operator inspect one selected person's supported historical location and activity while stepping through the existing frozen recorded-event playback window. For each selected event, request the already-defined Stage 7 as-of projection at that event's exact logical time and run sequence. Keep the current hotel map and current person panel explicitly live; present the historical projection as a separate, clearly labelled playback result.

This is a read-only consumer of the Stage 7 contract. It does not add another history store, infer a whole-world snapshot, or change simulation execution.

## Source contract and current seams

- The Stage 4 roadmap entry in `.agents/roadmaps/version-two/roadmap.md` says to add route/activity history consumers after Stage 7's source-complete history writer and as-of projection integrate. That prerequisite is present on this base.
- `world/history_views.py::person_state_at` validates the supported run contract and coverage interval, applies the optional `through_sequence` only at the requested timestamp, reduces normalized source-linked person events in `(simulation_time, sequence)` order, and returns unknown for legacy/out-of-coverage/invalid history. It never reads current `Person.location` or mutable `Activity` as history evidence.
- `config/urls.py` exposes `/api/runs/{run_id}/people/{person_code}/state-at/` as `person-state-at`.
- The existing recorded playback in `frontend/src/App.jsx` freezes a window of persisted run events and advances its cursor by sequence. Its current copy correctly says the map and person panel remain at current run state. The cursor event already carries the exact logical `time` and durable `sequence` needed by `person_state_at`.
- `.agents/roadmaps/version-two/feature-map.md` currently describes Stage 7's endpoint as an API, not historical playback UI. This slice adds only a selected-person historical state inspector attached to the existing event cursor; it does not render the map or all people as of the cursor.
- ADR-0003 requires replay to use committed recorded inputs/order without new Jev calls. ADR-0048 and the Stage 7 07e5 plan keep current mutable rows non-authoritative for history and require unknown outside declared complete coverage.

## Observable behavior

1. With a run loaded, the operator freezes or steps the existing recorded event window. If a person is selected and playback is paused, the playback panel requests that person's state at `at=<selected event time>&through_sequence=<selected event sequence>`. While auto-play is running, it clears any prior projection and prompts the operator to pause before inspecting the current cursor.
2. Render the returned projection as of that exact cursor, including the displayed time and sequence. At a same-time tie, successive event sequences can show distinct states because each request retains the exact sequence cut.
3. Render `at_location` as a historical location and `in_transit` as the recorded departure leg (`from` to `to`). Do not interpolate a point, use a stored route/target to complete travel, or call a destination arrival before a persisted arrival event.
4. Render active activity only from the returned typed projection (`id`, kind/code, status/stage/wait reason where present); render `none` only when the projection reports it. Do not use current intention/activity as a fallback.
5. Render `known: false` as an explicit unknown result with the coverage/reason from the API. On network/HTTP failure, render an unavailable/error state. Never fall back to current person state, event actor/location fields, route targets, or schedules.
6. Label the map and ordinary person panel as current state while playback is active. Do not overlay one historical person's marker on the live positions of other people, which would imply a coherent whole-world historical snapshot.
7. Changing run, selected person, frozen event window, playback cursor, or playback-active state clears/replaces the previous projection and invalidates every request started under the prior key. In particular, when auto-play starts during a paused-cursor request, its late response must be discarded and must not restore a historical result during playback. Do not issue one full-history reduction query per auto-play tick: `person_state_at` replays the covered source events from the declared start, so requests occur only while paused (including manual previous/next steps).
8. No selection shows a short instruction to select a person. Selection and playback do not mutate run revision, create events, advance simulation time, or invoke a decision provider.

## Scope and file boundaries

Expected implementation files:

- `frontend/src/App.jsx`: issue the cursor-bound as-of request and render the historical result beside the existing selected playback event, with stale-response protection and explicit live-vs-historical labels.
- `frontend/src/index.css`: style the compact historical-state result using existing panel tokens and accessible unknown/loading/error states.
- `frontend/src/personStatePlayback.js`: pure URL/response presentation helpers used by the React consumer, if needed for meaningful dependency-free tests.
- `frontend/src/personStatePlayback.test.js` and `frontend/package.json`: Node's built-in test runner for the actual helper consumed by the UI, if the helpers are introduced. Do not add a dependency solely for this slice.
- `.agents/roadmaps/version-two/feature-map.md`: revise only the UI playback row to record the implemented selected-person-at-cursor inspector and retain the explicit non-claim that this is not whole-map historical reconstruction.
- This JIT file.

Do not change `world/history_views.py`, `config/urls.py`, event writers, models, migrations, run revision, current person serialization, Stage 7 source contract, or the event playback event feed unless exact-main review finds the existing API cannot satisfy the contract. If the API must change, stop and refresh this JIT before altering backend scope.

## Tests and falsifiable proof

- Add dependency-free Node tests against the exact helper imported by `App.jsx`. Verify it builds the `state-at` request from the selected event's `time` and `sequence` (including equal-time sequence distinctions), and preserves the API's unknown/unavailable results instead of substituting current state. Verify location, in-transit leg and active/none activity render from the response only. Add a deferred-response test that starts a paused-cursor request, switches the request key to auto-play before resolving it, and proves the late response cannot become visible.
- Break the request helper by omitting `through_sequence`; demonstrate that the same-time cursor test fails, then restore the implementation and rerun it.
- Focused frontend validation: the helper tests, `npm run lint`, and `npm run build`.
- Run the existing Stage 7 `PersonStateAtApiTests` on the exact main source to validate the consumer's backend contract: same-time ordering, in-transit/arrival state, legacy/out-of-coverage unknown, malformed cursor rejection, and no mutable-current-state backfill. Do not rewrite these Stage 7 tests unless a demonstrated interface defect requires a separately reviewed scope change.
- Review the React request lifecycle for stale responses on cursor/run/person/playback changes; verify that starting playback invalidates an in-flight response, auto-play causes no repeated state-at requests, and the consumer has no write API, advance call, model/provider path, or mutation of the frozen playback window.
- `git diff --check` must pass. Do not claim whole-run, whole-map, or all-person replay; do not claim support for intervals whose Stage 7 coverage response is unknown.

## Validation resources

The Node tests and frontend checks require no runtime database. The Django contract tests use the standard isolated worktree helper and disposable test database; if invoked, first read the local simulation operations skill and schema/run lifecycle runbook, record an exact helper lease in `roadmap-coordination/resources.md`, run only the focused test label above, then remove only that helper by the named check/apply command and verify its container, volume, network and ports are absent. No long-lived API, Vite server, Run, provider/model call, Session 1/2 resource, Run2, or preserved Stage7 resource is in scope. If JIT review finds Django contract tests unnecessary for this frontend-only consumer, document the evidence and omit helper setup.

## Acceptance

- Each displayed historical state is bound to the selected persisted event's exact logical time and sequence.
- Replaying the same frozen event window deterministically requests the same cursor projection; same-time sequence cuts remain distinct.
- Auto-play does not launch a history reduction request on each tick; pausing at a selected event produces the exact cursor projection.
- Starting auto-play while a paused-cursor request is pending keeps the historical projection hidden even if that old request resolves later.
- Valid covered history shows only the Stage 7 location/activity projection. Legacy, unsupported, incomplete, or out-of-coverage history remains unknown, and transport errors remain visibly unavailable.
- Current map/person UI remains labelled current while the separate projection shows historical state; no historical marker is mixed with other current people.
- No API write, logical-time change, event creation, option/decision change, or provider invocation is introduced.
- Exact-plan review passes before code edits; final source diff gets a new fresh owner-owned GPT-6 Luna/medium exact-head review and findings are fixed/re-reviewed until clean; final handoff is one OPEN/DRAFT PR.
