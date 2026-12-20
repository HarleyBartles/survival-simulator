# Scenario manifest domain module JIT

## Authority and source base

This child JIT is refreshed at owner branch HEAD `0a7ed3f42d1612b1b4a848ee9b00a5ad4c391b22`. The owner branch `codex/s4-scenario-run-summary-projection` is based on exact `origin/main@24f22bd1ce7190bb258e6068c2951d96e681beec` and contains reviewed Run-summary, catalog and scenario-configuration projection batches. The manager owns the common decomposition plan and serial rolling integration.

## Source map and domain boundary

`world/scenario_manifest.py` owns the Pydantic `ScenarioManifest` persisted-identity schema and two pure projections: `scenario_manifest_for_preset(preset)` builds the creation-time identity, while `scenario_manifest_payload(run)` returns `None` for historical/null manifests or validates and serializes persisted identity for Run detail. This is scenario-domain behavior, not generic API infrastructure. `world/scenarios/` already owns scenario definitions, catalogs, configuration, bootstrap specification and summary projections.

Move the full schema and both functions to `world/scenarios/manifest.py`. Update direct production imports in `world/scenario.py` and `world/runs/projections.py` to the domain-owned module. Keep `world/services.py`'s existing compatibility import stable. Retain `world/scenario_manifest.py` as a small compatibility facade exporting the same `ScenarioManifest`, `scenario_manifest_for_preset`, and `scenario_manifest_payload` names from the new module. Do not edit migrations, models, payload call sites, manifest validation or the run creation/detail flows.

## Contracts to preserve

- `schema_version` remains strict integer version 1; `scenario_code` remains strict string validated against `SCENARIO_NAMES`; `definition_version` remains non-empty strict string; unknown keys remain forbidden and the model remains frozen.
- Creation continues to serialize the selected preset code and its current definition version. Run detail continues to return `None` for legacy null manifests, validate stored manifest content, and reject mismatch between manifest scenario code and `Run.scenario` instead of inferring a version.
- Preserve existing import paths during migration, including `world.scenario_manifest` and the `world.services` compatibility binding.
- No API shape, Run field, migration/model registration, historical inference, scenario behavior, or persistence changes.

## Validation and review

Run `world.scenarios.tests.test_scenario_manifest` to cover create/detail pinning, default identity, legacy null, retained definition version, mismatch failure and historical migration behavior. Also run `world.scenarios.tests.test_capacity_study_scenario.CapacityStudyRunApiTests.test_independent_guest_points_and_typed_roster_persist_through_create_and_detail` to cover the scenario-specific create/detail manifest route. Run `manage.py check`, compileall on changed modules, Ruff on changed modules and `git diff --check`. Obtain fresh exact-plan review before source edits and fresh exact-diff review on the final source commit. Do not add an import-placement test.

## Delivery and stop conditions

Commit the JIT and implementation on the isolated owner branch for manager-owned rolling integration; do not create a per-batch PR or edit the manager branch. Keep the broad decomposition goal active. Stop if package movement requires changing schema validation, historical-run interpretation, persisted field semantics, route behavior, or migration ownership. Do not rewrite the manager-owned common plan.
