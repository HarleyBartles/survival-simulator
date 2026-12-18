# Stage 7 SimulationPage person history details extraction JIT

## Status and authority

This JIT covers one behavior-preserving presentation extraction from `PersonPanel` in `SimulationPage.tsx`. It does not authorize changing the selected-person detail API, history pagination/cursor rules, cache behavior, evidence or understanding semantics, routes, App state, playback, or simulation behavior.

- Exact base: `origin/main@fdf7ec3e5d0976f8167cc324b3c68b56d06c5e3e` (2026-12-18), including merged PR #346.
- Worktree: `C:\Users\hbart\.codex\worktrees\stage7-person-history-panel-followup\survival-simulator`.
- Branch: `codex/stage7-person-history-panel-followup`.
- Source at base: `frontend/src/pages/SimulationPage.tsx` is 708 lines; `PlaybackPersonStatePanel` and `HotelMap` are already separate feature components.
- Candidate: the existing `<div className="detail-scroll">` subtree inside `PersonPanel`, extracted as `frontend/src/features/simulation/PersonHistoryDetails.tsx`.

## Completed Artifact Custody

Retain `.agents/plans/repository-source-decomposition-plan.md`: it covers a mixed, incomplete repository inventory; refresh only its SimulationPage route and table row for this slice.

The prior `.agents/plans/stage7-simulation-page-person-state-panel-extraction-jit.md` is semantically complete. PR #346 merged its panel, helper, rendered tests, refreshed parent route, and command-fixture correction at the exact base above. Its durable outcomes are present in source, tests, and the parent plan. Retire that completed child JIT in this successor slice's first substantive commit and replace its sole parent-plan route with this current JIT. Do not retire the parent plan or any other artifact.

## Source and ownership map

`App.tsx` owns the selected-person detail query through `getPersonDetail`, and passes the selected person, `PersonDetail`, and cache updater to `SimulationPage`. `PersonPanel` owns the three older-history controls: visible counts, per-stream loading/error state, selected-person request fencing, and `loadOlder`. That function calls `getPersonHistoryPage` through the existing TanStack Query client, keeps the current stream-specific cursor and query key, merges/deduplicates/sorts results, then updates detail through the existing callback. Keep all of that in `PersonPanel`.

The `detail-scroll` subtree reads only `PersonDetail`, visible counts, per-stream loading/error state and the `loadOlder` callback. It renders meal and reception history; current understanding and raw evidence; pressure deferrals; the paginated decision/activity/event trail; and housekeeping visits. Extract this whole detail subtree as one typed, presentational feature component. Pass only the data needed to render, `formatSimulationTime`, and an `onLoadOlder(stream)` callback. It must not import React Query or API functions, own state/effects, construct cursors or query keys, merge history, or update cached detail.

`PlaybackPersonState` and its `PlaybackPersonStatePanel` are a distinct event-cursor projection boundary merged by PR #346. Do not duplicate, move or combine that code. Preserve `PersonPanel`'s profile, pressure, intention, current activity and empty-person presentation. Preserve all section order, visible wording, list order, keys, provider-attempt disclosure, loading/error state, button labels and disabled states.

The content remains under the same `SimulationPageFrame` and `.person-panel` ancestor. `SimulationPage.styles.ts` supplies descendant rules for `.person-panel h3`, `.detail-scroll`, `.fact-list`, `.fact-card` and `.provider-attempt-list`; retain their class names and DOM position so those styled-component selectors continue to apply. Do not edit styles or introduce another styling system.

The ADR index and ADR-0020/0027/0048 were reviewed. They govern the semantics and provenance of the data already supplied to this view. This slice only renders those fields; do not change claim resolution, evidence identity, unknown/coverage semantics, API validation, or the bounded-history contract. No ADR or feature-map change is expected.

## Behavior test first

The current frontend suite has API validation tests for `getPersonDetail` and `getPersonHistoryPage`, but no RTL test renders the selected person's history/understanding view or exercises its pagination callback. Add a focused `SimulationPage.test.tsx` integration test that renders the real `SimulationPage`/`PersonPanel` with a selected person and a stateful `PersonDetail` under a `QueryClientProvider`.

Use one known-understanding claim and an initial decision record with `history_has_older.decision_history = true`. Stub only the history-page GET to return a valid older decision. Assert that the claim and its rendered status/source context are visible, click “Load older decisions”, verify the existing cursor URL/query (`limit=50` and `before_id` from the first record), and assert the older decision appears alongside the existing history. This proves the visible section is wired to the existing page-owned pagination flow; it is not a file/import-shape test.

Add this test on exact base before extracting. Confirm it passes with the current `PersonPanel`, then temporarily prevent the decisions callback from reaching `loadOlder` and confirm the expected older decision is absent; restore production behavior. Only then move the JSX. Re-run the same test after extraction to prove the new child still receives the page-owned callback and data. If a minimal faithful page fixture cannot exercise this contract without changing App/API behavior, stop and report that precise test seam issue before source edits.

## Exact change and acceptance

1. Add `PersonHistoryDetails` with explicit typed props for `detail`, visible counts, loading/error state, time formatting, and `onLoadOlder`.
2. Replace only the existing `detail-scroll` subtree in `PersonPanel` with the feature component. Keep selected-person API fetching in `App`, and all pagination state, request/cursor construction, React Query calls, fencing, result merging and cache updates in `PersonPanel`.
3. Add the behavior test above. No change-detector or import-shape tests.
4. Preserve the exact HTML classes, heading/empty/loading/error text, evidence/understanding source and time labels, list ordering, pagination labels/disabled states, and same styled-component ancestry. Do not change `SimulationPage.styles.ts`.
5. Obtain fresh in-session exact-plan review and manager exact-plan review before any source/test edits. Then run the focused page/API tests, full frontend suite, typecheck, lint, build, and `git diff --check`.
6. Final diff is limited to this JIT, the parent plan route/table update, retirement of the completed prior JIT, `PersonHistoryDetails.tsx`, its page-level behavior test, and `SimulationPage.tsx` import/JSX changes. No App, API, style, schema, route, playback, or simulation changes.
7. Obtain a fresh independent exact-diff review, freeze PR title/body before hosted CI, publish one OPEN/DRAFT PR, and own required hosted checks through green handoff. When the applicable acceptance, local-validation, exact-head review, and hosted-check gates pass, follow the normal owner PR-to-green sequence and make the one-way ready-for-review transition. The manager independently verifies and performs serialized integration. The no-Run/provider/API behavior limits in this JIT constrain the work scope; they do not hold a successful PR in draft or require another user approval. A current explicit user pause or manager hold, an unmet acceptance/review/check gate, or an unresolved product decision affecting this change still stops readiness. This owner JIT does not grant merge authority; the manager owns the merge.

Stop and report if extraction requires behavior/API changes, changes ownership of the App query or `PersonPanel` pagination, alters ADR-governed understanding/evidence semantics, moves or duplicates `PlaybackPersonState`, or needs a second component to form a coherent boundary.
