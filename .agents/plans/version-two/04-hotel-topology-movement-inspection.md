# Hotel topology, movement and inspection Implementation Plan

Status: complete, merged in PR #52 at `3726d0b` after fresh independent review.

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the v2 hotel topology physically legible at its declared occupancy and let an operator inspect where a travelling person is going without presenting planned movement as completed movement.

**Architecture:** Keep the current orthogonal room footprints, shared-wall doors, directed connections, and stored route as the simulation's spatial authority. Define marker geometry once in Python, expose its feasible grid to React, and render only the person's recorded current location plus a clearly labelled planned route and destination. Add the missing staff-only kitchen to the staff-room topology. Do not add geometry or graph dependencies for this bounded rectangular hotel.

**Tech Stack:** Django, MySQL, SimPy, React, existing SVG floor map; no new package or database migration.

**Spec:** [V2 invariants](../../../docs/v2/simulation-invariants.md), [feature map](../../roadmaps/version-two/feature-map.md), [roadmap stage 4](../../roadmaps/version-two/roadmap.md), [v1 topology/playback evidence](../../research/version-two/first-version-audit.md).

**Execution Strategy:** Inline execution on `codex/v2-hotel-topology`, with the plan committed before implementation, one PR into `codex/version-2-simpy`, fresh independent review of the exact final head, and merge only after review is clean and available checks are green.

## Current base and code evidence

- **Implementation base:** `codex/version-2-simpy@705fd5ddd715ec703038ff17cf07978db8393a58` (PR #51 merged).
- `world/map_layout.py` uses a 12-unit pitch and 8-unit margin for capacity. `frontend/src/App.jsx` places people on an 11-unit pitch with ring radii 8 and 10. The declared capacity therefore does not prove that visible person markers fit without overlap.
- `world/scenario.py` creates dimensioned, shared-wall locations and aligned stairs, but the ground floor has no kitchen. Its room layout is rectangular and the existing door helper rejects edges whose spaces do not share a wall or aligned stair footprint.
- `world/models.py::Activity` already stores `origin`, `target`, `route`, `route_index`, `stage`, `started_at`, `due_at`, and `remaining_seconds`. `world/services.py::serialize_run` omits most route data from the person projection. The React map shows the current room and activity target name in the selected-person panel, but not the target identifier or route.
- `world/services.py::route_between` uses heap-based Dijkstra and stores the chosen connection sequence. The hotel's graph is small and route shape is already integrated with movement and persistence.
- The current physical-map API and tests in `world/test_api.py::test_100_person_floor_plan_fits_people_and_connects_spaces_at_doors` establish a useful geometry acceptance seam. Expand the same test coverage to check rendered marker bounds and the kitchen.

## Decisions and boundaries

- Treat map coordinates as one consistent abstract floor-plan unit, not metres. A marker's maximum ring radius is 10 units; lattice spacing is 22 units, leaving 2 units between selected rings. Keep at least the maximum ring radius between marker centers and a footprint edge.
- Use the same `map_layout.py` values for capacity calculations and an API `marker_grid` projection. React must use the projected pitch, margin and grid limits instead of duplicating dimensions.
- Choose a rectangular marker arrangement based on the footprint's available columns and rows. For every declared capacity, all marker centers and full selected rings must fit inside its footprint without overlap.
- Preserve aligned stairs on all floors, connected corridor/stair occupancy, shared-wall door placement, and room adjacency. The stair footprint may grow as necessary to hold its declared capacity at the new marker spacing; adjust adjacent corridor and ground-floor spaces without gaps or overlap.
- Add one ground-floor kitchen with staff-only access and a real shared-wall connection to the staff room. This is topology only: do not add cooks, duties, food inventories, or room service in stage 4.
- A map route is a planned route selected for an activity, not physical position or proof of arrival. Keep the person marker in their recorded `location_id`; show the current leg and final destination distinctly, and only highlight route edges on the selected floor. Do not interpolate through rooms or doors or synthesize arrival events.
- Keep the existing custom shortest-path routine. NetworkX offers weighted shortest-path and Dijkstra APIs, but for this small graph it adds a dependency without replacing meaningful complexity in the stored route contract. Shapely provides GEOS-backed planar operations, but rectangular shared-wall checks do not need polygon union, buffering, overlays or spatial indexes. Reconsider either only when topology introduces polygonal obstacles or materially larger routing needs. Sources: [NetworkX shortest paths](https://networkx.org/documentation/stable/reference/algorithms/shortest_paths.html), [Shapely manual](https://shapely.readthedocs.io/en/stable/manual.html).
- No new ADR is needed: this implements the already accepted geometry and inspectability direction without changing simulation authority or persistence architecture.

## Files and responsibilities

- `world/map_layout.py`: define marker radius, spacing and margin once; compute maximum grid dimensions, capacity and occupancy-specific grid arrangement.
- `world/scenario.py`: revise only coordinates/capacities needed for fitted markers, add the staff-only kitchen, and connect all new edges through valid physical doors. Preserve stable room/stair alignment.
- `world/services.py`: expose per-location `marker_grid` and active activity route fields (`origin_id`, `target_id`, route, current segment, stage and remaining duration) from already stored state.
- `frontend/src/App.jsx` and `frontend/src/index.css`: place dots from API-provided grid geometry; show current floor route through connected doors, final destination, and route/activity facts in the tooltip and person panel. Keep the marker at current recorded location.
- `world/test_api.py`: extend physical geometry and serialized activity assertions using observable run data. Add focused tests for grid capacity and fitted marker bounds through the existing run-creation/API path.
- `.agents/roadmaps/version-two/feature-map.md` and `.agents/roadmaps/version-two/roadmap.md`: close stage 4 only after review/merge, and record remaining non-claims.

## Acceptance

- At the maximum supported run size (100 people), every declared location capacity can be represented by its marker grid with full ring clearance inside the footprint; no capacity is calculated using a tighter spacing than the renderer uses.
- Every created `Connection` has a shared-wall door or an aligned cross-floor stair transition. Guest rooms remain adjacent in each row and share corridor walls; stairs are exactly aligned across floors. The kitchen is reachable from staff space, staff-only as a destination, and visibly labelled.
- A 100-person run serializes `marker_grid` values derived from the same backend geometry constants used to validate footprint capacity.
- For a person with a saved travel activity, the API identifies current location, route origin, current route segment, final destination, stage and remaining time from the persisted `Activity`; no route is invented from an intention label.
- The map displays the actual current location and uses the saved route as a planned overlay through visible doors. Cross-floor travel terminates at the aligned stairs on each visible floor; the tooltip/panel names the final destination and status. No future arrival is shown as completed.
- Same-floor activities and idle people do not show a travel path. Non-travel activities retain their target but do not get a movement overlay.
- Existing API contracts for people, routes, map geometry, and boundary state remain coherent. No migration or new dependency is introduced.
- Demonstrate any new negative/eligibility test can fail for its intended reason by breaking the behavior and restoring it before final publication.

## Task 1: Make physical occupancy and visible markers agree

**Files:** `world/map_layout.py`, `world/scenario.py`, `world/services.py`, `frontend/src/App.jsx`, `world/test_api.py`.

- [x] Replace the 12-unit capacity pitch with a named marker contract based on radius 10, spacing 22 and an edge margin at least 10; derive capacity from the full rectangular grid dimensions.
- [x] Serialize the derived per-space marker grid and make the React renderer use it for spacing, limits and marker bounds. Arrange markers for narrow and wide rooms without putting any marker ring outside the footprint.
- [x] Adjust the stairs, corridors and any public space footprints or declared capacities that no longer fit their marker grid. Keep all floor stairs aligned and every connection physically doorable.
- [x] Add a focused geometry test through run creation that proves the renderer's worst-case marker centers fit and do not overlap at each declared location capacity; break the capacity pitch once and confirm the test fails for the expected space.

## Task 2: Complete the staff topology and inspectable routes

**Files:** `world/scenario.py`, `world/services.py`, `frontend/src/App.jsx`, `frontend/src/index.css`, `world/test_api.py`.

- [x] Add a staff-only kitchen and a valid physical connection to the staff room; verify graph reachability and shared-wall door coordinates.
- [x] Project the existing persisted activity origin, target, route index, current leg and timing into the run-detail API without changing database state or route semantics.
- [x] Render the route as a planned path along the stored connection/door chain, with a separate final-destination cue. Keep the person dot at the current recorded location and explain cross-floor paths at each aligned stair.
- [x] Extend API/UI behavior coverage so activity data from a real persisted route drives the display; idle people have no travel activity, and only `stage == travel` renders a route. Confirm travel display in the browser for same-floor and cross-floor travel.
- [x] Update feature map and stage-4 plan checkboxes from the implemented API and rendered behavior; do not claim smooth interpolation, capacity enforcement for arbitrary future crowds, or broader travel performance.

## Task 3: Validate and close stage 4

- [x] Run focused geometry and API/UI coverage, the applicable backend checks, frontend checks, and `git diff --check`.
- [x] Inspect the 100-person layout and representative same-floor and cross-floor routes. Confirm the map is legible at Fit and labels the route as planned.
- [x] Request fresh independent Luna review of exact PR #52 head `1fc5c05f401463fa803f26548182413cafea1397`; clean review, no findings.
- [x] Merge after the clean review and available local checks; PR #52 merged as `3726d0b1b07005fddf7a147a1c72316dc5387762`, then fast-forward `codex/version-2-simpy`.

## Research

- NetworkX 3.7 documents weighted shortest paths and Dijkstra for graph routes; the hotel currently uses a small graph with a simple heap implementation and a persisted route format, so no dependency is justified here.
- Shapely 2.2 provides planar geometry operations backed by GEOS; current topology only needs axis-aligned rectangles and exact shared-wall checks, so introducing it would add surface without useful behavior. Reassess if obstacles, arbitrary polygons, line-of-sight, collision geometry, or spatial indexing enters scope.
