# Scenario Run construction decomposition JIT

Status: active implementation JIT, refreshed against exact `main@ef0b7f586bb07ee549c91729c43a06e80a55e497`.

## Goal

Decompose `world.scenario.create_storm_hotel_run` into cohesive scenario-owned setup modules under `world/scenarios/setup/`. Keep `world.scenario.create_storm_hotel_run` as the public compatibility entrypoint and sole outer transaction owner. Preserve observable construction behavior, persisted output, rollback, and current import and patch lookup contracts.

## Architecture and boundaries

The constructor is currently a 342-line orchestration path in `world/scenario.py:133-475`. It combines validation, Run setup, seeded preparation, layout persistence, bootstrap, and history persistence. Existing domain helpers already own hotel geometry (`world/hotel_layout_specs.py`), room inventory (`world/room_inventory.py`), bootstrap inputs (`world/scenarios/bootstrap_inputs.py`), initial world facts (`world/scenarios/initial_world_facts.py`), scenario manifest construction (`world/scenarios/manifest.py`), and bootstrap event ordering/reference remapping (`world/scenario_bootstrap_events.py`). Keep and call those helpers; do not duplicate their policies or fold them into a generic framework.

Use four cohesive internal responsibilities:

1. `world/scenarios/setup/inputs.py` resolves the preset, roster, schedule, population, seed, provider, and named Sandbox values in the current order. It returns an explicit immutable setup-input object. Existing validation functions and outcomes remain authoritative.
2. `world/scenarios/setup/layout.py` creates party and room inputs, invokes the named RNG streams and Faker, persists the Run's restaurant tables, locations, staff sleeping-place rows and bidirectional connections in the existing order, and returns a layout context for bootstrap.
3. `world/scenarios/setup/bootstrap.py` builds the current bootstrap inputs and runs the existing mixed-population path or the capacity-study guest/staff lanes, preserving the same resolved schedule, seed, meal values, event-key maps and returned state/history.
4. `world/scenarios/setup/persistence.py` persists people and cook slots, builds and orders initial event/evidence/task specs, verifies capacity-study mapped keys, persists events and history coverage, then persists StaffTask and Evidence rows in the current order.

`world/scenario.py::create_storm_hotel_run` keeps its signature and `@transaction.atomic` boundary, resolves/passes inputs, creates the Run row at its current point in the sequence, and orchestrates these named operations. No helper adds a transaction boundary. `world.runs.setup` continues to own HTTP setup; this slice does not move or change API handlers.

The existing `world.scenario` module remains the compatibility facade for its current imported constants and functions. Preserve the live patch points used by tests: `world.scenario._scenario_rng`, `world.scenario.Faker`, and `world.scenario.make_room_inventory` in `world/test_room_inventory.py`; `world.scenario.simulate_bootstrap_day` and `world.scenario._ordered_event_specs` in `world/scenarios/tests/test_capacity_study_scenario.py`. The wrapper must pass those current module attributes into the package helpers at call time so `patch.object` and `patch()` still affect the invoked behavior. Retain all other current `world.scenario` names imported by services, run setup, profiler, scenario and history callers.

Do not change scenario code strings, resolved manifest identity, `Run.bootstrap_ruleset`, Run fields, model/app labels, migration state, endpoint paths or payloads. Preserve party/profile identity and iteration order; profile, route, party and Faker seed domains and call order; room placement and layout record order; initial facts; capacity-study lane separation and causal/event/Evidence key remapping; event sequences and history coverage; and transaction rollback. The capacity-study rules in ADR-0055 remain capacity-study-only; ordinary scenarios keep the mixed bootstrap behavior.

## Source map at the exact base

| Exact source range | Current responsibility and required ordering |
| --- | --- |
| `world/scenario.py:134-238` | Resolve scenario and roster mode; validate typed roster, population, staff rooms, time-sharing, seed, provider, meal settings, cleaning/reception values, schedule, observation end and offer response. Validation failures here must precede Run persistence. |
| `world/scenario.py:240-264` | Persist the Run with manifest, settings, schedule, bootstrap ruleset and live start, then persist RestaurantTable rows. Keep this point after all current input validation. |
| `world/scenario.py:265-323` | Instantiate independent party/route/profile RNG streams and Faker; seed names; make parties, room slots, staff-room inventory, route durations and hotel layout specs. Keep the exact random/Faker call and iteration order. |
| `world/scenario.py:324-371` | Persist base and room Locations, corridor geometry updates and staff-floor Locations, optional StaffRoomSleepingPlace rows, occupancy validation, and both directions of each Connection. Preserve database creation order and code/identity mapping. |
| `world/scenario.py:372-412` | Build scenario bootstrap inputs and run bootstrap; capacity-study uses guest and staff populations in separate calls and merges their event-key maps; other scenarios use the existing mixed call. |
| `world/scenario.py:413-433` | Persist Person rows in profile order with supervisor references and starting state, then create cook slots from the resulting ordered people mapping. |
| `world/scenario.py:434-475` | Build initial fact specs, order events, verify capacity-study mapped keys, persist WorldEvents, set live-start history coverage from persisted event sequence, resolve event keys, then persist StaffTask and Evidence rows. |

`world.services.create_run` calls the compatibility constructor. `world.runs.setup.views.run_list` calls `world.services.create_run`; do not move or alter that HTTP/service surface. `world.scenario` is imported directly by services, people roster validation, scenario projections, profile tooling and many tests. Preserve its compatibility names and patch lookup semantics.

## Test audit and disposition

The audit at this base found no scenario construction tests that can safely be removed or combined. Existing tests assert independent persisted values, random-stream independence, causality, route/API behavior, compatibility and schema boundaries. Keep them; this plan does not shrink the suite.

| Current suite | Count | Disposition and behavior covered |
| --- | ---: | --- |
| `world/scenarios/tests/test_bootstrap.py` | 34 | Retain all bootstrap timing, meal/water history, seeded replay/variation, profile/name-stream independence, staff handoff, initial-state and persisted event/history checks. |
| `world/test_room_inventory.py` | 16 | Retain room algorithm constraints, persisted layout/connection order, profile independence, sleeping capacity, legacy readability/state guards and room-assignment effects. Add a rollback assertion to the existing late over-capacity failure test; see the demonstrated gap below. |
| `world/scenarios/tests/test_capacity_study_scenario.py` | 9 | Retain typed roster/persisted Run inputs, 60/80 matched guest state/history, profiler/UI distinction, invalid pre-create inputs, bootstrap ruleset, event-key and weather/meal Evidence remapping. Preserve both patched constructor dependencies. |
| `world/scenarios/tests/test_scenario_bootstrap_events.py` | 2 | Retain same-time event ordering and invalid causal-graph rejection; these constrain ordered key-to-sequence persistence. |
| `world/test_manager_coverage_scenarios.py` | 12 | Retain roster, schedule, population and staff-room setup/API cases. |
| `world/people/tests/test_staff_identity.py` | 13 | Retain persisted role/schedule/reporting identity and roster validation coverage. |
| `world/test_staff_room_time_sharing.py` | 14; `world/test_staff_room_coallocation.py` | 11 | Retain initial staff sleeping-place persistence and downstream grant/request behavior. Do not change co-allocation policy or lifecycle in this setup extraction. |
| `world/restaurant/test_tables.py` | 7; `world/test_meal_capacity.py` | 3 | Retain configured RestaurantTable identity/inventory and meal capacity validation coverage. |
| `world/runs/tests/test_run_configuration_api.py` | 24 | Retain setup route, create defaults/variants, validation, Sandbox-setting lifecycle, revision, freeze and lease behavior; no HTTP source edits in this slice. |
| `world/runs/tests/test_run_commands_api.py` | 20; `world/runs/tests/test_run_projection_api.py` | 11 | Retain these downstream Run-creation caller suites as compatibility and persisted-input smoke coverage. No unrelated assertions are consolidated. |
| `world/test_openapi_contract.py` | 12 | Retain route inventory, request/response schema and setup API contracts. |
| `world/scenarios/tests/test_scenario_manifest.py` | 7; `world/scenarios/tests/test_catalog_api.py` | 4 | Retain persisted definition-version/manifest, audience and catalog behavior. |

There is no `world/test_api.py` in this exact tree. Do not copy older inventories from prior bases. Unrelated service/runtime tests that happen to create a Run remain out of the scenario-construction test edit; the compatibility wrapper continues to serve them.

### Demonstrated behavior-test gap

`world/test_room_inventory.py::RoomInventoryScenarioTests.test_scenario_rejects_party_larger_than_room_sleeping_capacity` forces an oversized party with a patch to `world.scenario._scenario_rng`. The error is raised after `Run`, RestaurantTable and layout rows have begun to be written, but the current test asserts only the exception. Add before/after persisted-row count assertions for Run and its layout rows to prove the outer atomic constructor leaves no partial setup behind. Do not add a separate test or assert the decorator/source shape. Prove the assertion is sensitive by temporarily removing the constructor's `@transaction.atomic`: the test must fail because rows survive the late error. Restore the decorator and verify the test passes.

## Decisions and plan custody

This is behavior-preserving source decomposition; it makes no product or simulation-model decision and needs no new ADR. Preserve ADR-0003's persisted inputs/history/replay contract, ADR-0051's named first-class settings, ADR-0054's stable curated scenario identities and separate definition/bootstrap-rule versions, and ADR-0055's matched guest bootstrap invariant. Preserve the applicable simulation invariants for repeatable inputs, event/evidence causality and history coverage.

Retain the broader mixed-scope `.agents/plans/scenario-definition-and-authoring-jit.md` and manager-owned `.agents/plans/repository-source-decomposition-plan.md`; this JIT does not replace either. Link this child JIT from the scenario-definition plan as the current source-decomposition slice. Keep the completed `.agents/plans/run-setup-http-boundary-jit.md` as delivered provenance unless current custody review finds a later successor that meets the repository's retirement criteria. Do not edit the manager-owned decomposition parent or knot map.

## Tasks and acceptance

### 1. Review this exact-base JIT

- Recheck every source, caller, import/patch point and test statement against `ef0b7f586bb07ee549c91729c43a06e80a55e497`.
- Add a concise child-JIT link to the existing scenario-definition plan without changing its broader catalog/version/adoption authority.
- Validate relative links and `git diff --check`; commit the JIT/custody change and obtain fresh independent exact-plan PASS before source or test edits.

### 2. Decompose the complete constructor

- Implement the four cohesive setup responsibilities in `world/scenarios/setup/{inputs,layout,bootstrap,persistence}.py` (add only small typed value objects needed to make phase inputs/outputs explicit).
- Keep the decorated compatibility constructor in `world/scenario.py` as the only outer transaction and public call target. Keep model initialization and existing Django app/model labels unchanged.
- Keep source order and data flow documented above. Pass the five legacy patchable dependencies from the current `world.scenario` module attributes at call time; do not turn test patch targets into dead re-exports.
- Keep existing scenario/profile/roster helpers and constants importable from `world.scenario`; retain legacy caller imports without changing their paths.
- Do not edit `world.runs.setup`, `world.services`, Run schemas/migrations, bootstrap mechanics, provider code, manager-owned decomposition files or API schemas.

### 3. Add the rollback assertion and validate the behavior map

- Add the before/after Run, RestaurantTable and Location persistence assertions to the existing late scenario construction error test. Keep its existing meaningful patch to the facade `_scenario_rng`.
- Confirm the current seeded identity/order, layout, matched-bootstrap and causal/Evidence tests remain unchanged and pass. Confirm the direct legacy `world.scenario` imports and patch sites still execute.
- Prove the rollback assertion fails under the reversible `@transaction.atomic` removal mutation and passes after restoring the decorator. Add no shape-only test.
- Run the affected suites from the owner worktree; focused baseline is the files in the test map above. Include the Run command and projection compatibility suites. Run any additional exact call-site suite the final import scan identifies.
- Run Ruff, `manage.py check`, compile the new package, validate the docs links and `git diff --check`. Do not use the UI, create a live simulation Run, execute a study, or call a provider/model.
- Obtain fresh independent exact-diff PASS on the complete final commit chain. Fix any finding, rerun the affected test/evidence and get a fresh review.

### 4. Hand off

Deliver reviewed owner commits from exact base `ef0b7f586bb07ee549c91729c43a06e80a55e497` with the test map, test/mutation results, compatibility boundary, review result and exact resource cleanup status. Do not create a per-batch PR or edit the manager-owned shared parent/map.

## Stop conditions

- Stop if preserving the legacy facade/patch points requires moving another owner's HTTP, runtime, service, decision, housekeeping or provider surface; report exact symbols and callers before editing that surface.
- Stop if the constructor's call order cannot be preserved across setup phases without changing persisted row order, RNG/Faker consumption, bootstrap event/Evidence causality, history coverage or transaction rollback.
- Stop for a product or schema/API decision if the decomposition requires a new field, manifest/ruleset meaning, route, migration or persisted behavior.
- Do not execute a simulation Run or capacity study and do not call providers/models.
