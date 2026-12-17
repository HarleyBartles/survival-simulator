# Stage 7 SimulationPage HotelMap extraction JIT

## Status and authority

This is a narrow source-refactor JIT routed from the merged [repository source and test decomposition plan](repository-source-decomposition-plan.md). It covers one presentational extraction only. It does not authorize a second component, shell/state redesign, API/schema/backend/simulation change, styling-system change, CSS file, or capacity-study work.

- Exact source base: `main@535e42b44b9849634f6e964380c8fee94bdd325b` (2026-12-17), refreshed after PR #319 merged. #319 changes only `frontend/src/appShell.test.tsx` to wait for the cleaning-duration option, resolving the previously reproduced base-only readiness failure; it does not change the HotelMap seam. #317 assigns the first backend person-history projection extraction and changes `world/services.py` plus its JIT; the only frontend-relevant repository-plan addition points to that backend JIT. `SimulationPage.tsx`, its styles, `App.tsx`, and HotelMap source remain unchanged from d0a2339.
- Worktree: `C:\Users\hbart\.codex\worktrees\stage7-sim-page-presentation\survival-simulator`.
- Branch: `codex/stage7-sim-page-presentation`.
- Source target: `frontend/src/pages/SimulationPage.tsx`.
- Target component: `frontend/src/features/simulation/HotelMap.tsx`.
- Current source count: 888 lines. `HotelMap` occupies lines 44-201 with its `hasDimensionedMap` guard; the page imports only React map hooks plus `floorView` and typed simulation payloads for that component.

The original source slice was implemented and reviewed at d0a2339. After the base refresh, obtain a fresh independent exact-plan review before any further implementation source changes or final handoff; the rebase itself left this slice's source diff unchanged.

## Seam and ownership evidence

The decomposition plan identifies `HotelMap` as a local presentation boundary and directs hotel-map ownership to remain within the simulation feature. The current map accepts four explicit inputs: the read-only `SimulationRun`, selected floor, selected person ID, and a callback that requests selection. It derives geometry, occupants, route overlays, accessible marker labels and SVG from those inputs. Its only local state is zoom/container width, with a `ResizeObserver` scoped to the map element.

The component does not fetch data, mutate run state, own routing, advance playback, issue provider work, or write simulation state. `App` retains selected-person identity, run/session state and the sole playback timer. `SimulationPage` continues to own map panel composition and passes the same inputs. The existing `SimulationPageFrame` styled-components wrapper remains in place, so existing descendant class selectors continue to apply without changing `SimulationPage.styles.ts` or adding CSS.

The current `appShell.test.tsx` covers the persistent simulation shell, playback loop and route navigation, but no frontend RTL test covers hotel-map marker interaction. Add focused behavior coverage for the accessible current-person marker: the rendered SVG identifies its floor, the marker label exposes person/role/activity, and mouse click plus Enter- and Space-key activation call the typed selection callback with the original person ID. For the custom `role="button"` SVG marker, Space keydown prevents its default page-scroll behavior and Space keyup activates the marker once. Keep the existing Enter behavior. Assert the callback and default prevention through the rendered marker, not source shape. Establish the test against the current component before changing its handlers; demonstrate sensitivity by temporarily removing the Space handling and confirming the focused test fails for the missing activation/default prevention before restoring the code.

## Exact changes

1. Move `HotelMap` and its map-only `hasDimensionedMap` type guard to `frontend/src/features/simulation/HotelMap.tsx`.
2. Declare an explicit `HotelMapProps` interface with `run: SimulationRun`, `floor: number`, `onSelectPerson: (id: number | string) => void`, and `selectedId: number | string | null`.
3. Keep the implementation and JSX behavior unchanged. Keep imports limited to React map hooks, `floorView`, and map/person/run types.
4. Import the extracted component into `SimulationPage.tsx`, remove only the original local component/helper and now-unused imports, and retain the same `<HotelMap ... />` call and placement.
5. Add the focused RTL behavior test described above. Do not add test-only production branches or change the test to assert module/file structure.
6. Leave `App.tsx`, `SimulationPage.styles.ts`, API contracts, router/playback state, all backend/runtime files and other sessions' resources untouched. No ADR or feature-map disposition change is expected for a behavior-preserving ownership move; revisit only if code review finds a durable product/architecture decision changed.

## Acceptance and stop conditions

- `HotelMap` has an explicit typed prop boundary and remains under the simulation feature.
- Dimensioned SVG floor, occupants, route/stair annotations, zoom controls, selected marker size, mouse activation, Enter activation, and accessible Space activation retain their intended behavior.
- A non-dimensioned run still renders the current status message.
- The focused RTL test passes after extraction and fails when mouse click, Enter, or Space activation is independently broken; Space keydown also cancels default scrolling.
- Current app-shell route/playback test, including #319's readiness wait for option 900, passes; no second playback timer/controller is introduced.
- No API request, endpoint/schema, scenario, persistence, simulation behavior, stylesheet, or App ownership changes appear in the diff.
- Run focused map plus app-shell tests, then full `npm test`, `npm run typecheck`, `npm run lint`, `npm run build`, and `git diff --check`.
- Obtain a fresh independent exact-head review and green required hosted Django and Frontend checks before handoff. Keep PR draft, with title/body frozen before the first hosted run.

Stop and return to the manager if implementation requires changing App's state/playback ownership, API/data contract, route behavior, or any active other-session source boundary. Keep the parent decomposition plan and this JIT until the completing PR merges; retire planning artifacts only after merged main contains the completed scope and its durable findings.
