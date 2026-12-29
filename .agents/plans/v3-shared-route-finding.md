# V3 Shared Route Finding Plan

> **For agentic workers:** Use the native, session-owner execution lane: implement this bounded extraction in this session, then obtain a fresh independent whole-change review.

**Goal:** Give v3 domains one shared implementation of shortest routes and reachable distances over the Run's directed connections without changing route choice or domain eligibility.

**Architecture:** `world.v3.routing` owns graph traversal only. It reads direct Run-scoped connections, excludes locked edges, and preserves the existing distance-then-location-ID-path ordering. It returns location codes and travel seconds, or `(None, None)` when unreachable. Restaurant, housekeeping, choices, sleep, recreation and meal waiting retain their own activity-specific access and eligibility rules.

**Execution Strategy:** `manual` - one shared algorithm is used across tightly coupled option-generation and durable travel paths; tests and caller replacements need one coordinated change.

## Scope and contracts

- Connections are directed. No reverse edge is implied.
- Locked connections are unavailable to both route construction and reachable-distance ranking.
- Among equal-distance paths, preserve lexicographic comparison of the sequence of database location IDs, not location-code order.
- A same-location route remains the singleton location-code path with zero seconds. An unreachable destination remains `(None, None)`.
- Routing establishes physical reachability only. Keep role, location offering, access, knowledge, work, schedule and activity eligibility with their current domain owners.
- Preserve housekeeping's obligation ordering: due time, shortest travel seconds, then room code.

## Review focus

- Equal travel time still selects the same location-ID path even when the competing location codes sort in the opposite order.
- A locked or reverse-only edge cannot make a destination reachable; reachable distances use the same directed, unlocked graph.
- Restaurant, housekeeping, sleep, recreation, meal-wait, water and choice callers continue applying their own validation after route lookup.
- Persisted routes and deadlines remain stable, and existing route revalidation behavior remains unchanged.

### Task 1: Characterize observable route behavior

**Files:** new `world/v3/test_routing.py`.

- [x] Add a small Run graph fixture and behavior tests for direction, locked edges, shortest path, location-ID tie-breaking, same-location and unreachable results.
- [x] Cover reachable distances with directed and locked edges, including the existing travel-distance ranking contract.
- [x] Prove the tie-breaking assertion fails when the comparator is deliberately changed to choose the competing path, then restore the implementation.

### Task 2: Extract the shared route seam and update consumers

**Files:** new `world/v3/routing.py`; `world/v3/restaurant.py`; `world/v3/housekeeping.py`; `world/v3/choices.py`; `world/v3/sleep.py`; `world/v3/recreation.py`; `world/v3/meal_service_wait.py`.

- [x] Add `shortest_route(run, origin_id, target_id)` and `reachable_distances(run, origin_id)` with the preserved contracts above.
- [x] Replace both domain-local shortest-route implementations and housekeeping's distance-only implementation with the shared helpers.
- [x] Replace imports of `restaurant._shortest_route` in v3 consumers with the routing module API; remove obsolete heap imports.
- [x] Keep activity-specific route eligibility and access checks in their existing domains.

### Task 3: Validate, review and integrate

- [x] Run the new routing tests and focused restaurant, housekeeping, water, recreation, meal-wait and sleep coverage through the complete Django suite.
- [x] Run Django checks, migration-state validation and the complete Django suite.
- [x] Verify no runtime v3 consumer imports the restaurant-private route helper.
- [x] Assess ADR and roadmap alignment; no ADR is needed for this behavior-preserving implementation extraction.
- [ ] Obtain a fresh independent exact-head review, pass all four required hosted checks, merge, fast-forward main, and verify the configured root MCP status and Run inventory.

## Stop conditions

- Stop if the current call sites need materially different graph semantics; keep those semantics explicit and seek a bounded contract before generalizing.
- Stop if the extraction changes route tie-breaking, directedness, locked-link behavior, unreachable handling, persisted route values or activity-specific eligibility.
- Do not add occupancy, access-control, schedule, knowledge or multi-modal routing to the shared helper.
