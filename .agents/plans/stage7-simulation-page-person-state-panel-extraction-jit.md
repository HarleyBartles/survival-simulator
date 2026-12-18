# Stage 7 SimulationPage person-state panel extraction JIT

## Status and authority

This is one behavior-preserving presentation extraction under the [repository source and test decomposition plan](repository-source-decomposition-plan.md). It authorizes moving the historical person-state panel's JSX to the simulation feature and correcting the existing app-shell test fixture to the already-current durable Run command contract. It does not authorize moving the panel's query/request controller, changing route or playback ownership, changing API transport/contracts, changing simulation behavior, or extracting another component.

- Exact refreshed base: `origin/main@de4e0d1be331f33a4b983a9a3595d41cd643ead5` (2026-12-18). PR #345 added only `.agents/skills/using-simpy/SKILL.md` after base `c1e041393030004e40a41b74d2162480f959ee0d`; source/test inventory and this slice's scope are unchanged. PR #344 updated only Stage 1 plans and roadmap dispositions after the earlier audit base `a395df1a88d4733991a42bc564b215c41c173353`; PR #343's Stage 2 changes were backend-only. The supplied assignment base `a5cd7f4247088096c7f388f5d6e165f60ed5b7f1` was refreshed before the source audit.
- Worktree: `C:\Users\hbart\.codex\worktrees\stage7-sim-page-presentation-followup\survival-simulator`.
- Branch: `codex/stage7-sim-page-presentation-followup`.
- Source count at refreshed base: `frontend/src/pages/SimulationPage.tsx` is 723 lines; `HotelMap` was already extracted by PR #318.
- Selected component: `frontend/src/features/simulation/PlaybackPersonStatePanel.tsx`, a pure, typed rendering boundary for the historical person-state panel.

Completed Artifact Custody: retain the parent decomposition plan. Its source, test, backend, engine and frontend inventory remains mixed-scope and incomplete. This slice refreshes only its SimulationPage row and does not retire the parent plan or the earlier HotelMap JIT.

## Current source and ownership map

`App.tsx` is the sole `SimulationPage` importer and owns the persistent shell, run state, route integration and single playback controller. `SimulationPage.tsx` retains the `PlaybackPersonState` controller: it derives the person/event request key and URL, fetches through the existing TanStack Query client and `getHistoricalPersonState`, applies `createPlaybackRequestFence` / `requestHistoricalPersonState`, and computes `historicalPersonStateView`. `personStatePlayback.ts` remains the owner of those pure request/projection helpers. The only fetched historical-state request stays the same.

Move only the existing `<section className="historical-person-state">` JSX into `PlaybackPersonStatePanel`. Give the panel explicit typed presentation props: the already formatted cursor label and a display-only discriminated content model (`instruction`, accessible `status`, or known `facts` with optional coverage). Build that model in the existing `PlaybackPersonState` controller from person code, play state, request validity, matching projection and derived historical view; keep all request/playback and projection decisions there. The child must not receive controller flags, request keys/URLs, projection objects, or query/API dependencies. `formatClock` is shared with `PersonPanel` and task/offer UI, so keep it in `SimulationPage.tsx` and pass the already formatted cursor label. Keep `SimulationPage.styles.ts` unchanged: the new feature component remains beneath `SimulationPageFrame`, and all current descendant selectors continue to apply.

The `PersonPanel` candidate is not in scope: it owns person-history pagination, API calls, race fencing, and detail merging alongside its presentation. The inline recorded-event summary is not a cohesive extraction. No App, route, transport, page-state, or simulation boundary moves.

The exact-base full frontend suite exposes a stale test fixture in `appShell.test.tsx`: it mocks `/api/runs/42/advance/` as a direct `{}` response, while `simulationApi.ts::runCommand` requires a durable command submission `{command_id, status, created}` followed by terminal status `{command_id, status, result, error_code}` from `/api/runs/42/commands/{id}/`. The resulting response-validation failure stops auto-advance after the first mocked POST, so the existing route-persistence test's second-advance assertion cannot pass. Update only this fixture to return the existing command contract and preserve its existing cross-route playback assertion. Do not change `App.tsx`, `simulationApi.ts`, or expected playback behavior.

## Exact change

1. Add `PlaybackPersonStatePanel` under `frontend/src/features/simulation/` with a small explicit props interface and only the presentation markup currently in `PlaybackPersonState`.
2. In `SimulationPage.tsx`, retain all query, request-fence, request-key, URL, and projection/view logic. Derive the display-only content model in the existing controller, replace only the current presentation JSX with the child component, and remove only imports/types that are now unnecessary in the page. Preserve the existing key and placement under recorded playback.
3. Extract the status-selection conditional into the pure typed `playbackPersonStateContent` helper under `frontend/src/features/simulation/`, and have the existing controller call it. Keep the display-model type with the helper so the page can compose the model and the panel can render it without exporting non-component values from a React page module. Add focused RTL coverage that calls this same helper with the unknown-coverage view, renders its returned content through `PlaybackPersonStatePanel`, and asserts the status clearly reports unknown plus the boundary that distinguishes historical projection from current map/person state. Existing `personStatePlayback.test.ts` covers URL cursor fidelity, projection formatting, unknown projection values, request fencing, playback suppression, and visible request errors, but no test currently covers this mapped/rendered panel contract. Prove sensitivity by temporarily mutating the helper's unknown branch to generic unavailable text and observing the focused RTL test fail, then restore the intended mapping.
4. Update only `appShell.test.tsx`'s fixture for the existing durable `/advance/` command submission/status API. Preserve its assertion that auto-advance continues across route navigation; do not weaken it or change production code.
5. Preserve current source-linked wording, coverage range, location/activity labels, loading/error/invalid-cursor states, ARIA labels/status/live region, class names, and event clock/sequence formatting. No new user-facing behavior is intended.

## Acceptance and stop conditions

- The extracted panel receives only a cursor label and typed display-model variant; it has no controller flags, request/projection objects, hooks, query client, API calls, state mutation, routing, playback control, or simulation behavior.
- `PlaybackPersonState` keeps the same query key, URL, stale time, request fencing, stale-result handling, projection conversion and React key.
- Screen output, labels, coverage, error/unknown/loading states and descendant styles remain unchanged.
- The page and focused RTL test call the same pure display-model helper; its unknown-state branch mutation fails the rendered unknown-coverage assertion.
- Run focused panel and `personStatePlayback` tests, then the full frontend test suite, typecheck, lint, build and `git diff --check`.
- Final diff is limited to this JIT, the refreshed parent plan, the extracted panel, its pure content helper and focused behavior test, the `appShell.test.tsx` command-contract fixture update and the import/JSX reduction in `SimulationPage.tsx`. No production App/API/simulation behavior changes. No ADR or feature-map disposition changes are expected for a pure ownership move; reassess only if implementation reveals a durable contract change.
- Obtain fresh independent exact-diff review and exact-head hosted required checks. Freeze PR title/body before hosted CI, publish one OPEN/DRAFT PR, and hand off without marking ready or merging.

Stop if the move needs to change App state/playback ownership, route behavior, API transport/contracts, simulation behavior, or another active session's source boundary. Keep the parent decomposition plan and this child JIT until the completing PR merges; retire planning artifacts only in a successor slice after confirming the full parent scope and promoted outcomes are present on main.
