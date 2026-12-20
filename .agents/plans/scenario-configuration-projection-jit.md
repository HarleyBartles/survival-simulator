# Scenario configuration API projection JIT

## Authority and exact source

This child JIT is refreshed at owner branch HEAD `b9f88174`, after the reviewed `/api/codex/` projection extraction. The work remains on `codex/s4-scenario-run-summary-projection`, based on `origin/main@24f22bd1ce7190bb258e6068c2951d96e681beec`. The manager owns the common decomposition plan and rolling integration branch.

## Source map and boundary

`world/scenarios/urls.py` owns the namespaced `scenarios:configuration` GET route. `world.scenarios.views.scenario_configuration` reads the `audience` query parameter, defaults to `setup`, rejects any value outside `setup` and `tooling` with the existing `_error(ValueError(...))` HTTP shape, and returns a `JsonResponse` containing static configuration assembled from scenario catalog/configuration and default constants. It performs no ORM query.

Move only successful response payload assembly to `scenario_configuration_payload(audience)` in existing `world/scenarios/projections.py`, beside `scenario_run_summary`. Leave HTTP method handling, audience default/validation, error response, route, and `JsonResponse` in the view. The projection may call `scenarios_for_audience(audience)` and `capacity_study_configuration(MAX_SUPPORTED_PERSON_COUNT)` and read existing domain option/default constants; do not change these canonical sources or scenario semantics.

## Required compatibility

- Preserve all response keys, values and current option ordering for both `setup` and `tooling` audiences.
- Preserve `profiler_scenarios` as a separate tooling payload that remains available through the existing API shape.
- Preserve defaulting, invalid-audience status and error body, GET-only behavior and route name/path.
- Add no database access, persistence, scenario/bootstrap behavior, schema/API contract change, or product default change.

## Validation and review

Run `world.scenarios.tests.test_catalog_api.ScenarioConfigurationAudienceTests` and `world.scenarios.tests.test_capacity_study_scenario.CapacityStudyRunApiTests.test_profiler_catalog_is_separate_from_the_ordinary_ui_scenario_list`. Also run `world.test_openapi_contract.OpenApiResponseContractTests.test_health_and_scenario_configuration_success_bodies_match_the_schema`, which checks this endpoint's response schema. These cover setup/tooling filtering, invalid-input behavior, profiler visibility and API shape. Do not add a placement test. Run `manage.py check`, compileall on changed modules, Ruff on changed modules and `git diff --check`; get a fresh exact-plan review before source edits and fresh exact-diff review on the final source commit.

## Delivery and stop conditions

Commit the JIT and implementation on the owner branch for manager-owned rolling integration; do not create a per-batch PR or edit the manager branch. Keep the broad People/history API decomposition goal active. Stop if payload composition depends on request state beyond the validated audience, needs query/schema/API changes, or moving it changes any option, default or error contract. Do not rewrite the manager-owned common plan.
