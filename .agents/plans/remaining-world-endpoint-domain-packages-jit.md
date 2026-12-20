# Remaining World endpoint domain package JIT

## Authority and exact base

This is a behavior-preserving Django HTTP/package extraction in the existing `world` app. Exact refreshed accumulation base: `PR #358` head `eb2ccfb53b06c0f9b0746501de5fb92d51a04afa`, based on main `7e30c03e1e3d757a15df103131e4acf73b0486d8`. The previously integrated Run, People and History package batch is part of the base. The manager-owned accumulation PR is the only delivery target; do not open a per-batch PR. Refresh this JIT and the source/route map if the shared head changes before source work or handoff.

The parent decomposition plan's accepted package direction controls this slice: one installed Django app, domain-owned views and URLconfs, package-local tests, and a root URLconf that composes package URLconfs. External paths, methods, request/response contracts and service/data ownership remain unchanged. No simulation behavior, provider execution, model, schema, migration, or dependency change is in scope.

## Source audit and proposed package map

At the exact refreshed base, the five remaining handlers in `world.views` and `manager_dashboard` in `world.dashboard_views` are registered directly in `config/urls.py`. Existing domain route includes for `runs`, `people` and `history` establish nested URLconf composition. Since d42fa41b, intervening source batches add reception inquiry-choice persistence in `world/reception/inquiry_choices.py` with an injected `world/services.py` call, and same-time action-phase orchestration in `world/decision_orchestration.py` with its `world/services.py` callback and tests. They change service behavior/ownership and planning docs only; neither batch touches `config/urls.py`, the selected endpoint modules, endpoint patch targets, or route callers. The exact base routes and endpoint ownership are otherwise unchanged.

| Current endpoint/function | Domain package destination | Route name after move |
| --- | --- | --- |
| `health` | `world/health/views.py`, `world/health/urls.py` | `health:status` |
| `codex` | `world/catalog/views.py`, `world/catalog/urls.py` | `catalog:codex` |
| `validate_staff_roster` | `world/people/views.py`, separate `world/people/roster_urls.py` | `people-roster:validate` |
| `decision_providers` | `world/providers/views.py`, `world/providers/urls.py` | `providers:catalog` |
| `scenario_configuration` | `world/scenarios/views.py`, `world/scenarios/urls.py` | `scenarios:configuration` |
| `manager_dashboard` in `world/dashboard_views.py` | `world/management/views.py`, `world/management/urls.py` | `management:dashboard` |

`config/urls.py` will keep the admin route and include those package URLconfs under the exact existing prefixes: `/api/health/`, `/api/codex/`, `/api/staff-roster/`, `/api/decision-providers/`, `/api/scenario-configuration/` and `/api/manager-dashboard/`. Existing nested Run/People/History includes remain intact. Each package URLconf declares its own `app_name` and empty-path handler for the mounted prefix. The roster route remains `/api/staff-roster/validate/` through a people-owned auxiliary URLconf because the existing `people` URLconf is also mounted beneath `/api/runs/<run_id>/people/`.

Keep handler dependencies and ownership unchanged:

- Health continues calling `pending_migrations()` and returning the same 200/503 JSON fields/statuses for current, pending, or unreadable migration state.
- Codex continues serializing the same typed catalog constants from `world.codex`.
- Roster validation continues parsing with `StaffRosterValidationRequest`, resolving schedules, calling `analyze_staff_roster`, and serializing with `_staff_roster_analysis_payload`; it remains `csrf_exempt` and POST-only.
- Provider catalog continues calling `decision_provider_readiness()` and constructing the same response from `DECISION_PROVIDER_CATALOG`; no probes or credentials are added by the move.
- Scenario configuration retains setup/tooling audience validation, profiler scenario inclusion and every existing constant/catalog projection.
- Manager dashboard retains DEBUG and loopback gates, wrong-method 405 behavior after the same gates, no-store header and `build_dashboard_snapshot()` call.

No local view calls another local view over HTTP. No root compatibility view registry is retained. Keep existing data/readiness/catalog/service functions in their current modules; this slice moves only HTTP handlers and routes.

## Caller, patch and test map

All current external clients use literal stable paths and therefore need no frontend/profile URL changes. Update internal reverse callers to the namespaced names across `world/test_openapi_contract.py`, `world/test_capacity_study_scenario.py`, `world/test_manager_coverage_scenarios.py`, `world/runs/tests/test_run_api.py`, `world/test_scenario_catalog.py`, `world/test_provider_selection.py`, and any exact-base scan results. Change direct imports of `scenario_configuration`, `codex`, `validate_staff_roster`, and manager dashboard handlers to their new package modules. Preserve patch lookup-site semantics: provider readiness is patched at the new `world.providers.views` lookup, and dashboard snapshot is patched at `world.management.views`.

Move focused behavior tests with their owning endpoint:

- `world/test_scenario_catalog.py` to `world/scenarios/tests/test_catalog_api.py`.
- `world/test_provider_selection.py` to `world/providers/tests/test_provider_selection.py` (the module covers provider default/selection, readiness endpoint and readiness probes).
- `world/test_dashboard_api.py` to `world/management/tests/test_dashboard_api.py`, updating imports/patch target.
- Move `world/test_staff_roster_coverage.py` to `world/people/tests/test_roster_validation.py`, since it covers pure roster coverage and the roster endpoint. Move its codex-only HTTP assertion into the catalog endpoint test module so the people suite no longer imports the catalog view.
- Move codex endpoint-only assertions from `world/runs/tests/test_run_api.py` and `world/test_staff_roster_coverage.py` into `world/catalog/tests/test_codex_api.py`; retain Run behavior tests that use codex as a reference while updating their reverse name.
- Move the shared `roster_fixture()` into `world/people/tests/support.py`, because the exact-base Run API, capacity-study, and staff-room coallocation test modules all import it. Keep the roster-only `HOUR` constant local to `world/people/tests/test_roster_validation.py`, and update all three consumers to the explicit support path.

Keep `world/test_openapi_contract.py` as a cross-domain contract suite. Update its route reversals and manager-dashboard imports/patch target, but preserve its recursive included-URL inventory and checks of every public route/method and response schema. Preserve mixed scenario/Run integration tests in their current behavior modules, updating only their direct view import and namespaced reverse call. An exact `rg` scan must confirm no remaining imports/references to `world.views` or `world.dashboard_views` and no unqualified old route-name reversals.

## Acceptance and validation

- The six existing public paths and allowed methods resolve exactly as before. Namespaced `reverse()` calls produce each exact prior path, and the OpenAPI URL inventory remains equal to declared paths/methods.
- Response body, status, headers, CSRF behavior, input validation, exception mapping, audience filtering, provider readiness fields, local-only dashboard exposure and health readiness behavior remain unchanged. OpenAPI schemas and frontend/profile literal paths do not change.
- Package URLconfs own their handlers and route names; `config.urls` only composes package URLconfs apart from Django admin. Existing Run/People/History package routes remain unchanged.
- Behavior tests move with scenario, provider, manager dashboard, roster and catalog concerns. Cross-domain contract tests remain in the OpenAPI suite. All existing patch targets are updated to the actual lookup site.
- No references remain to deleted centralized `world.views` or `world.dashboard_views`. No model/import-registration, transaction, service, schema or migration ownership changes.
- Run focused package tests plus all changed reverse/OpenAPI and route-contract tests. Run Ruff, compile and `git diff --check`; follow repository pre-commit for the broader source gate.
- Obtain fresh exact-plan review before source edits and fresh exact-diff review after implementation. Deliver the reviewed commit for sequential integration into the current manager-owned PR #358, refreshed to its exact current head. This refresh includes the disjoint reception inquiry choice commit `5e08ec1d`. Do not create a separate PR.

## Stop boundary

Stop and report the exact contract if any endpoint cannot move without changing its public path/method, status/body/header, validation, privacy/local-only behavior, provider probe, query/transaction/service ownership, OpenAPI schema, model/migration registration or frontend transport. Do not add a central catalog/route/view registry or HTTP calls between package views. Do not change manager-dashboard behavior while moving its handler/tests. Do not expand into provider lifecycle, catalog source-module relocation, OpenAPI redesign, frontend transport changes or unrelated test reshaping.
