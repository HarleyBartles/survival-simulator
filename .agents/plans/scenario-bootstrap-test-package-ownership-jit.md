# Scenario and bootstrap test-package ownership JIT

## Status and exact base

Source base: current main `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`, which contains PR #359 at tree head `f4fa29ae275da5bbfe9fc08c1afe1657364619db`. PR #359 added the Run/knowledge read-test package moves and `world/runtime/snapshot.py`; it did not change the four scenario/bootstrap test modules, their callers or their production patch targets. The four source test paths listed below remain at the root on this exact base. The current owner branch starts from `a532f7ee`; hand the complete batch to the manager for new accumulation PR #360.

## Goal and boundary

Move the cohesive scenario and bootstrap behavior tests from the `world/` root into the existing Django-style `world/scenarios/tests/` package. The package already owns `test_catalog_api.py` and the scenario setup views/URLconf. Preserve each test method, fixture semantics, assertions, and all production imports and patch lookup targets. This is a test ownership move only; do not extract or change scenario/bootstrap source.

Move these exact modules without changing their test behavior:

- `world/test_bootstrap.py` to `world/scenarios/tests/test_bootstrap.py` (34 behavior tests for seeded bootstrap, state/history, guest/staff and meal behavior).
- `world/test_scenario_bootstrap_events.py` to `world/scenarios/tests/test_scenario_bootstrap_events.py` (2 event-order/causality tests).
- `world/test_capacity_study_scenario.py` to `world/scenarios/tests/test_capacity_study_scenario.py` (9 typed setup, guest/staff lane, API and persistence tests).
- `world/test_scenario_manifest.py` to `world/scenarios/tests/test_scenario_manifest.py` (7 Run scenario identity/readback and migration-consistency tests).

The existing `world/test_openapi_contract.py` imports `capacity_study_roster` from the capacity-study test module. Move that helper unchanged to `world/scenarios/tests/fixtures.py` and update both test imports to use the package fixture. Do not change the helper's roster values or defaults. Keep the cross-domain OpenAPI test at the root. Keep `world/test_manager_coverage_scenarios.py` at its current path: the parent plan's exact source audit records its four classes as crossing manager, reception obstruction and API setup, so it is not a scenario-only test owner.

The moved modules use absolute production imports, test class names and existing test method names. Preserve production patch paths including `world.bootstrap._initial_history`, `world.scenario.simulate_bootstrap_day`, `world.scenario._ordered_event_specs`, and `world.runs.views.create_run`. The scenario package already has `tests/__init__.py`; no new application, discovery registry, compatibility alias or source-module relocation is needed.

## Existing test and caller map

At base `a532f7ee`, test discovery still loads `world.test_bootstrap.HotelBootstrapKnowledgeTests` (34 tests), `world.test_scenario_bootstrap_events.ScenarioBootstrapEventOrderingTests` (2), the four classes in `world.test_capacity_study_scenario` (9), and two classes in `world.test_scenario_manifest` (7). Their target labels are the corresponding `world.scenarios.tests.*` modules. The prior PR #359 test-package changes moved the distinct Run/knowledge read classes out of `world/test_api.py`; they did not touch these paths. `world/scenarios/tests/test_catalog_api.py` already runs from the package. `world/test_openapi_contract.py` is the only production-independent test module importing a moved test helper; it must use the package fixture after the move.

The test modules directly exercise production paths under `world.bootstrap`, `world.scenario` and `world.runs.views`; moving the test module must not retarget those patches to the test package. No production source imports these test modules. Repository-wide scans found no runtime/config/CI command pinned to their old Django test labels. The older scenario/bootstrap implementation JIT and the current scenario-definition/matched-seed plans name some old labels; refresh those references in this same docs batch so the plan collection points at the package paths. The parent inventory's file paths are an explicitly historical screen from base `353674406c05616a59d072d11ce016cc87655b20`; annotate the current route there rather than rewriting that baseline as if the moved paths existed at the measured base.

## Acceptance and validation

- Git recognizes `test_bootstrap.py`, `test_scenario_bootstrap_events.py`, and `test_scenario_manifest.py` as 100-percent content renames. The capacity-study module retains every test class, test method, assertion and helper behavior; its only edits remove the helper definition and replace its import with the package fixture. The fixture body is byte-identical to the removed helper, and the OpenAPI test changes only its fixture import.
- Focused Django discovery using the new qualified labels finds and passes all 52 moved tests plus the cross-domain OpenAPI contract group. No test is added or removed.
- The current-main source tree at `a532f7ee` passed the required hosted Django check on exact PR #359 head `f4fa29ae275da5bbfe9fc08c1afe1657364619db` (run `50636325622`). This test-only move makes no application-source changes; locally, run the focused moved-suite group on the new package labels. PR #360's hosted Django check is the final full-suite gate on the accumulated candidate.
- The parent decomposition plan is manager-owned. In the combined PR #360 it should record that PR #359 moved the Run/knowledge read test classes and integrated the snapshot leaf, retire the completed `.agents/plans/run-and-knowledge-read-test-packages-jit.md` and `.agents/plans/world-runtime-snapshot-projection-jit.md` after promoting their durable source/test ownership and removing inbound links, then link this JIT as the next package-local scenario/bootstrap test move. Keep the historical inventory base and counts labeled as historical.
- `git diff --check` passes; fresh exact-diff review confirms no behavior, source, schema, API, Run, provider/model, or runtime change.

Do not add behavior tests, snapshots, wrappers, or import-shape assertions for this path move. If Django discovery does not find the moved cases, if any external consumer depends on the old test-module import path, or if retaining the test helper requires changing its values/behavior, stop and record the exact blocker. Keep the mixed manager-coverage suite deferred until its cross-domain tests can be grouped by behavior without changing test semantics.

## Custody and handoff

Keep this scenario/bootstrap test-ownership JIT through PR #360. It does not supersede scenario or bootstrap behavior contracts. The parent and its completed PR #359 child-JIT custody updates are manager-owned; hand the exact plan/test commits to the manager for the new accumulation branch. Do not edit or push the manager's shared branch.
