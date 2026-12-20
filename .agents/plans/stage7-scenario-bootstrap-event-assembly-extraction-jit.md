# Stage 7 scenario bootstrap event assembly extraction JIT

## Status and authority

This is a behavior-preserving structural implementation JIT for the scenario/bootstrap decomposition sequence. It is refreshed to manager integration base `codex/repo-decomposition-integration@157988b3fb74a8af15ac5542ce49ce91a38a2fcf` on 2026-12-19. Since the prior reviewed plan base `6f26c67fe24c7ec6e62e8f5015f1807321157369`, commits `8a23681e` and `157988b3` added service read-projection planning and staff-work payload mapping/coverage; neither changed scenario or bootstrap source/tests. The base also contains Session 2's reviewed `world.scenario_rosters` extraction and the reconciled repository inventory. Root `origin/main` remains `353674406c05616a59d072d11ce016cc87655b20`. Refresh both source and plan before implementation if either integration or main advances. This JIT authorizes only the structural move, behavior-level coverage listed here, and required validation. It does not authorize scenario/product behavior changes, study execution, a Run, provider/model work, schema/API changes, or runtime/resource use beyond the owner's isolated test helper.

The parent [repository source and test decomposition plan](repository-source-decomposition-plan.md) remains live and mixed-scope. Preserve it, the completed roster extraction JIT through its completing integration, and the matched-bootstrap behavior JIT. The inventory/custody refresh, service mapper/read-projection routes and roster extraction are now present together on the base. Update only the scenario/bootstrap sequence row to route from the roster foundation to this event-assembly slice; preserve the service routes and full inventory.

## Decision and boundary

Extract the existing scenario-bootstrap event assembly helpers into `world.scenario_bootstrap_events`:

- `_BOOTSTRAP_EVENT_REFERENCE_FIELDS` and `_remap_bootstrap_event_references` / `_remap_bootstrap_event_key_reference`;
- `_merge_capacity_study_bootstrap_lanes`, including its shared storm-root, distinct people, unique keys, causal links, and namespaced lane-key map checks;
- `_ordered_event_specs`, including same-time causal topological order and its existing failure conditions;
- `_event`, which converts an already ordered spec and sequence map into a `WorldEvent` object.

These helpers transform in-memory event specifications and construct unsaved model objects. `world.scenario.create_storm_hotel_run` remains the scenario façade and owns the complete `@transaction.atomic` constructor, Run/person creation, the global merge/order call site, `sequence_by_key`, evidence projection, and all database writes (`bulk_create` and related persistence). The new module must not call the database, start a transaction, create a Run, generate a seed, or run a bootstrap lane.

Retain imports/re-exports in `world.scenario` for every moved symbol, including private helper names currently used by the constructor and tests. This preserves direct imports and patch lookup such as `patch("world.scenario._ordered_event_specs", ...)`. Keep the call through the `world.scenario` module global so existing call-site patches still intercept it. Do not redirect tests merely to make the new module appear covered.

No event kind, key, namespace, payload allowlist, event priority, causal relation, same-time ordering, sequence assignment, Evidence mapping, history coverage, Run setting, or persisted result may change. Do not move scenario selection/catalog/manifest, roster/population logic, `_scenario_rng`, profile or person generation, `world.bootstrap.simulate_bootstrap_day`, live engine/RunRuntime behavior, or SQL ownership.

## Source, imports, callers and test evidence

At refreshed base `157988b3fb74a8af15ac5542ce49ce91a38a2fcf` (the same scenario/bootstrap source as `6f26c67fe24c7ec6e62e8f5015f1807321157369` because the intervening commits changed only service code and planning documentation), `world.scenario.py` is the transaction-owning constructor and keeps the event pipeline in one call path. The lane merge and remappers are pure dictionaries/lists transformations. `_ordered_event_specs` groups by logical time and uses a stable `(priority, key)` heap while respecting same-time causal parents; it rejects duplicate keys, unknown causes, causes later than their child, and causal cycles. `_event` resolves event-key payload fields to the already assigned sequence values and constructs a `WorldEvent` instance; it does not save it.

The capacity-study path invokes `_merge_capacity_study_bootstrap_lanes` only after guest and staff lanes have each returned. It uses the returned key maps while building bootstrap `Evidence`, then feeds the combined specs through the same ordering, sequence and persistence path as ordinary scenarios. ADR-0055 requires identical guest initialization across staffing arms and complete staff-only histories; the lane mapping must preserve both source-lane presence causes and the shared storm-root causal relation. Ordinary scenarios continue to use their existing single mixed lane.

Existing behavior coverage is intentionally retained in its current suites:

- `world.test_capacity_study_scenario` verifies matched guest state/history and staff-only histories, merged event/evidence references, unique keys, source-lane causal links and persisted sequence resolution across real Run-create behavior.
- `world.test_bootstrap` verifies seeded histories, same-seed replay, cross-seed variation, causal ordering and persisted event sequences for the ordinary bootstrap path.
- `world.test_room_inventory.RoomInventoryScenarioTests` protects scenario construction patch points and the isolation of seeded generation from names/room placement.
- `world.test_scenario_manifest` protects the Run's curated scenario identity/version boundary.

Current direct tests patch `world.scenario._ordered_event_specs`; preserve that patch path and test discovery. A source-shape/import-only test is prohibited.

## Behavior coverage and validation

Before editing source, run the existing relevant behavior groups on the exact implementation base. Add a small pure behavior test for `_ordered_event_specs` only if the audit still confirms no direct assertion of its same-time priority/key tie rule and malformed causal graph behavior. The assertion must exercise the actual ordering result (for example, independent roots sorted by priority/key while a child remains after its same-time parent) and the failure must identify the specified graph error. Prove the new test can fail by temporarily breaking that ordering rule, observe the assertion failure, restore the implementation, and rerun the test. Do not add redundant end-to-end assertions already proved by the capacity-study/bootstrap suites.

Keep the relevant existing tests in place and run at least:

```powershell
python tools/run.py worktree-python -- manage.py test world.test_capacity_study_scenario world.test_bootstrap world.test_room_inventory.RoomInventoryScenarioTests world.test_scenario_manifest --parallel 1
```

Then run the full Django suite serially on the owner-isolated helper. Also run `python -m compileall world/scenario.py world/scenario_bootstrap_events.py`, the required repository hook/checks, and `git diff --check`. Do not start an API server or worker, create/advance/resolve a Run, or make provider/model requests. Use the exact worktree's generated `.env` and marker for its helper and clean only that owned helper after tests, following the local-simulation-operations skill.

## Acceptance criteria

1. `world.scenario_bootstrap_events` owns only the selected event merge, key-reference remapping, stable causal ordering and unsaved `WorldEvent` projection functions, with one-way imports and no Run/database transaction owner.
2. `world.scenario` preserves every legacy name and callable patch target; the constructor still invokes the compatibility names and retains all writes and transaction scope.
3. Existing capacity-study and ordinary bootstrap behavior tests pass unchanged, including seed/replay, causal/evidence links, event order and scenario-manifest coverage. Any added direct ordering test is behavior-level and failure-first.
4. The semantic `worldevent`/`Evidence`/history/API output is unchanged for the same inputs and seed. There is no migration, API, rule, RNG, model or product change.
5. Fresh exact-diff review confirms the move preserves call lookup, dependency direction and transaction boundary; required local and hosted checks pass before manager handoff.
6. The parent plan names the completed roster foundation followed by this selected event-assembly seam, and preserves remaining mixed repository work.

## Stop conditions

Stop and return for review if preserving the old `world.scenario` patch/call surface requires a broader caller migration; if moving `_event` creates an import cycle or model-registration problem; if a behavior test exposes a mismatch in event keys/order/Evidence; if the change requires seed, causal policy, persistence, API/schema, transaction, RunRuntime, provider or product-semantic changes; or if the current base no longer contains the roster foundation. Do not expand into `create_storm_hotel_run`, generic scenario factories, bootstrap simulation phases, roster/manifest/catalog work, runtime state, or database writes.
