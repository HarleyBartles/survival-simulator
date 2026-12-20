# Codex catalog API projection JIT

## Authority and exact source

This JIT is for owner branch `codex/s4-scenario-run-summary-projection`, refreshed at exact source HEAD `cd16938974979852a1377f001802582f204f3ad2`. That branch is based on current `origin/main@24f22bd1ce7190bb258e6068c2951d96e681beec` and includes the reviewed Run scenario-summary projection batch. Keep this child JIT and implementation in the owner worktree; the manager owns the common decomposition plan and rolling integration branch.

## Source map and boundary

`world/catalog/urls.py` owns the namespaced `catalog:codex` GET route and points to `world.catalog.views.codex`. That handler applies `require_http_methods(["GET"])` and currently constructs a static JSON mapping from canonical values in `world.codex`: contract id/version, terms, pressure catalog and deferral policy, traits, conditions, intentions, activities, meal-service windows, staff-family crosswalk, jobs, shifts, schedules, and settings. The function performs no ORM query and has no request-dependent output.

Move only that mapping construction to a pure `codex_payload()` function in new `world/catalog/projections.py`. Keep the Django handler, GET decorator, URL name/path, `JsonResponse` status/content type, and request/transport ownership in `world/catalog/views.py`. Keep all source definitions and `serialize_catalog` in `world.codex`; do not create a generic serializer registry, alter the catalog contract, or move shared definitions. No other `codex` response consumer needs a module-level import: `world.runs.tests.test_run_api` reads the endpoint by `reverse("catalog:codex")` to validate person intention and event references.

## Required compatibility

- Preserve every top-level response key and its current value, including `PRESSURE_DEFERRAL_POLICY.model_dump(mode="json")` and enum `.value` conversions.
- Continue deriving catalog lists and maps from the same canonical `world.codex` constants and `serialize_catalog` calls, with the same ordering semantics.
- Keep `world.catalog.views.codex`, `catalog:codex`, its GET-only behavior and HTTP response unchanged.
- Add no database access, persistence, scenario behavior or API version/schema change.

## Validation and review

The existing behavior tests are `world.catalog.tests.test_codex_api.CodexApiTests` (both tests) and `world.test_openapi_contract.OpenApiResponseContractTests.test_health_and_scenario_configuration_success_bodies_match_the_schema` (which also validates the `/api/codex/` response against its schema). Run both. These assert concrete payload and schema semantics; do not add a module-placement/change-detector test. Also run `manage.py check`, compileall on changed modules, Ruff on changed modules and `git diff --check`. Obtain fresh exact-plan review before source edits, then fresh exact-diff review on the final source commit. Fix findings and repeat affected validation/review.

## Delivery and stop conditions

Commit the JIT and source as owner commits on the existing branch for handoff to the manager-owned rolling PR; do not create a per-batch PR or edit the manager branch. Keep the broad People/history API decomposition goal active. Stop if inspection shows catalog output depends on request state, catalog generation has a material side effect, or the move changes any route, payload or canonical catalog contract. Do not retire or rewrite the manager-owned common plan.
