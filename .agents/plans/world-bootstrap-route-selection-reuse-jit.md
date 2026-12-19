# Reuse the shared route selector in bootstrap

## Status and scope

- Status: Proposed implementation JIT, refreshed to exact shared integration base `310c47a7ce578a37994dec03e7fe24bff3ee5549`. `world/bootstrap.py` and `world/movement.py` are unchanged from audit base `271f9297c4dc01d9ae2c109174c166f6478f45f6`; `8554d44b..7cfe660f` added the `resolve_decisions` coordinator, `7cfe660f..a3a8783d` added room-visit read projections, `a3a8783d..098d5010` extracted the same-time engine ordering helper, and `098d5010..310c47a7` extracted staff-profile/schedule read projections. These intervening changes did not touch bootstrap or movement. The engine ordering helper is integrated at `098d5010`; the staff-profile projection is integrated at `310c47a7`.
- Work type: one behavior-preserving helper consolidation. This plan does not authorize a change to the bootstrap model or seeded simulation behavior.
- Target: remove the duplicate shortest-route algorithm from `world/bootstrap.py` and bind its existing `_route` name to `world.movement.route_between`.
- Out of scope: extracting or restructuring `simulate_bootstrap_day`, moving its nested processes, changing option eligibility or order, changing RNG use, events, profiles, Run construction, persistence, or transaction ownership. The parent decomposition plan now routes this follow-on as compatibility-preserving reuse, not phase extraction.

## Source evidence

At the exact base, `world/bootstrap.py` is 1,321 lines. Its `simulate_bootstrap_day` function spans lines 205-1321 and contains the seeded profile initialization plus the SimPy day pipeline. The function's local processes close over shared `people`, per-person `rngs`, `events`, `last_updated`, `outside_cause`, storm state, and SimPy resources. Event emission, process scheduling, and mutation of those shared structures are interleaved. Moving one of these closures would require an explicit state/ordering contract beyond this JIT.

The separate module-level `world.bootstrap._route` at lines 96-123 is a pure shortest-route selector over the same adjacency shape used by `world.movement.route_between` at `world/movement.py:6-29`. Inside `simulate_bootstrap_day`, lines 222-224 build a dictionary keyed by string location codes, with ordered adjacency lists and nonnegative integer `Connection.travel_seconds` weights supplied by scenario construction. Both functions return a list of `{"to", "seconds"}` legs, `[]` for the same location and `None` when unreachable. Both settle equal-cost candidates by `(cost, location code)`, update predecessors only for a strictly shorter route, and retain the first equal-cost edge in adjacency order. The bootstrap copy uses a sorted list; the shared helper uses a heap. For these supported inputs, the different queue data structures produce the same selected path and leg order.

The bootstrap route helper is used by reachable-option projection, movement, meal-window feasibility, and staff travel-time calculations. Route legs are observable: `move_to` emits one causal `MOVED` event per leg. The route helper consumes no RNG and emits no events itself, so replacing only its implementation leaves the ordered pipeline and its RNG draw sites intact while requiring exact route parity.

`world.scenario.py` is the only production caller of `simulate_bootstrap_day`. It imports `EVENT` and `simulate_bootstrap_day`, calls the bootstrap once for ordinary scenarios, and calls it in separate guest and staff lanes for `capacity_study`. `create_storm_hotel_run` remains decorated with `@transaction.atomic`; bootstrap returns in-memory state and event specifications, and scenario construction owns persistence and event sequencing.

The public-to-tests compatibility surface is narrow and should remain intact. `world/test_bootstrap.py` imports `EVENT`, bootstrap enums, `_initial_history`, `_person_rng`, and `simulate_bootstrap_day`. One test patches `world.bootstrap._initial_history`; no current caller or test imports or patches `_route`. Keeping `_route` as an alias preserves the old module lookup for any downstream patching. Capacity-study tests patch `world.scenario.simulate_bootstrap_day` and the scenario event-order helper, not the route function.

## Decision boundary

The large `simulate_bootstrap_day` pipeline remains retained. The proposed follow-on is a small compatibility-preserving reuse of the existing pure route selector, not a decomposition of the bootstrap function or a claim that a new bootstrap phase has been identified. `world.movement` already owns and behavior-tests route selection. The nested `activity_options` closure is not selected: it combines current route reachability, mutable profile/supervisor snapshots, simulation time, typed state construction, and `build_options`; moving only its final adapter would split that projection without establishing a clearer owner. `_initial_history` remains in place because it consumes the per-person RNG and appends causal history while updating profile references. The parent decomposition plan continues to retain the ordered pipeline and routes only this narrowly bounded helper-reuse candidate.

## Implementation steps

1. Refresh this JIT and the worktree to the exact integration head assigned for implementation. Obtain a fresh exact-plan review before edits.
2. Keep all existing calls in `world/bootstrap.py` as `_route(...)`. Import `route_between` from `world.movement` under the compatibility name `_route`, then remove the duplicate local implementation and the now-unused `math` import.
3. Do not rename the call sites, move them, precompute routes, sort/normalize adjacency, or wrap them in a new adapter. Preserve the `_route` module binding so current and downstream patch paths remain available.
4. Keep `simulate_bootstrap_day` and every nested process unchanged. Keep `_person_rng`, `_initial_history`, `EVENT`, enum exports, the scenario wrapper, and all persistence/event-materialization logic unchanged.
5. Before changing the route implementation, add a behavior test for `world.bootstrap._route` on an equal-cost graph and demonstrate it fails when a temporary mutation selects the other route, then restore the implementation and show it passes. The assertion must check the selected route result, not import identity or source shape.
6. Run the focused behavior suites and the full serial Django suite under the implementation worktree's ordinary isolated test helper. Do not start an API server, mutate or advance a Run, or call a provider/model.

## Validation and acceptance

- Existing `world.test_movement` behavior tests continue to pass for lower-total-cost paths, equal-cost tie selection, same-location routes, and unreachable destinations.
- The new bootstrap route behavior test locks the existing equal-cost result (`alpha` is selected ahead of `zeta`) and fails under a tie-selection mutation; this tests the route contract used by bootstrap, not module/import shape.
- Existing `world.test_bootstrap` tests continue to pass unchanged, including overnight staff timing and handoff ordering, multi-leg movement/event timing, rain exposure causality, meal windows and completion, same-seed replay, changed-seed variation, and display-name independence.
- Existing `world.test_capacity_study_scenario` and `world.test_scenario_bootstrap_events` tests continue to pass unchanged, preserving separated guest/staff bootstrap lanes, event-key remapping, causal references, and stable event order.
- Do not add an import-shape or source-shape test. The new equal-cost route assertion is required because current `world.test_movement` covers only the shared helper and no existing bootstrap test asserts its prior tie result. Prove the test fails under a route-selection mutation before restoring the implementation.
- Fresh exact-diff review confirms that the only behavior dependency changed is the pure route implementation, the `_route` binding remains, and no RNG call, event, profile state, transaction, or Run-persistence boundary moved.
- Run `git diff --check`, compile the touched Python modules, focused suites, and the full Django suite. No migration, API contract, or ADR change is expected for this reuse-only change.

## Stop conditions

Stop and retain the current implementation if exact graph parity cannot be established for supported inputs, if an existing behavior test changes event path/order/time, if preserving `_route` lookup requires broader caller changes, or if the work needs any adjustment to the seeded pipeline, RNG stream, causal event rules, scenario lanes, transaction, RunRuntime, or persistence. A behavior mismatch is not permission to harmonize the two route policies inside this slice.

## Interpretation limits

This change would consolidate duplicate route-selection code. It would not decompose `simulate_bootstrap_day`, establish a new bootstrap phase boundary, change simulation performance claims, or authorize a feature or scenario-design change.
