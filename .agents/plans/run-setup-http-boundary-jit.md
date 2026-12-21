# Run setup HTTP boundary implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task.

**Goal:** Move the Run collection create and Sandbox-settings HTTP handlers into `world.runs.setup`, preserving existing URL names and behavior, then deliver reviewed owner commits for manager integration.

**Architecture:** `world.runs.setup.views` owns both methods on the Run collection URL because GET list and POST create share the same path and reverse name, plus the per-Run settings POST. `world.runs.setup.urls` is composed by the existing `world.runs.urls` namespace without introducing another URL namespace. Other Run operations remain in `world.runs.views`.

**Tech Stack:** Python 3.13, Django 6.1, Django TestCase/TransactionTestCase, MySQL test database, maintained OpenAPI 3.1 document.

**Spec:** [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md), current `/api/runs/` operations in [`docs/api/openapi.yaml`](../../docs/api/openapi.yaml), and the assigned Run setup HTTP boundary.

**Execution Strategy:** `manual` - one tightly coupled HTTP module and URL composition change; the collection GET and POST share one route/name, settings writes depend on existing transaction/fence behavior, and three test modules patch the current creator lookup. Sequential work with a fresh exact-plan review and a fresh final-diff review avoids artificial per-task handoffs.

## Global Constraints

- Keep `/api/runs/` GET and POST and `/api/runs/{run_id}/sandbox-settings/` POST paths and methods unchanged.
- Preserve URL names `runs:list` and `runs:sandbox-settings`, status codes, JSON/error bodies, decorators and middleware behavior.
- Preserve Run creation validation and service transaction ownership, and keep Sandbox settings row locks, runtime-lease checks, queued-command checks, revision changes and serialization unchanged.
- Move the creator's patch lookup to `world.runs.setup.views.create_run` and update all three current tests that patch the old lookup; no stale patch target may remain.
- Do not change Run schema, OpenAPI shape, production simulation behavior, commands/advance, engine, services, decisions, housekeeping or provider surfaces.
- Do not create or use a live Run, provider/model call, or shared runtime resource. Bounded owner-isolated Django test setup is allowed.
- Do not edit the manager-owned repository decomposition parent or shared knot map.

## Review Focus

- The nested setup URLconf must keep `reverse("runs:list")` and `reverse("runs:sandbox-settings", args=[run_id])` stable without a new `setup` namespace.
- The collection route must keep GET list and POST create dispatch on the shared path, including method rejection and CSRF behavior.
- Patching `world.runs.setup.views.create_run` must intercept the actual POST-create call; invalid preflight and roster-validation requests must still prove the creator was not called.
- Sandbox settings must retain atomic `select_for_update` ordering, live owner/queued-command rejection, READY-only updates and revision behavior.
- OpenAPI route inventory and response-contract tests must continue to exercise the same URL names, methods and JSON contracts without schema drift.

---

## Exact source map and test disposition

Base is exact `main@c1874560f9eb152f689c9e206804c68f3bedb93b`.

- `world/runs/views.py::run_list` currently owns GET list and POST creation on one `@csrf_exempt` / `@require_http_methods(["GET", "POST"])` route. GET uses `run_list_summaries()`. POST parses through `world.api.http._body`, validates provider/scenario/population/roster/settings, calls the imported `world.services.create_run`, serializes the created Run, and returns 201 or the current `_error` response. Move this combined handler unchanged into the setup package so the shared-path method dispatch remains one view.
- `world/runs/views.py::run_sandbox_settings` currently owns POST settings validation and writes. It accepts nonempty partial updates of `guest_room_cleaning_seconds` and `reception_service_capacity`; inside `transaction.atomic()` it locks the Run, requires READY, locks/reads `RunRuntimeLease`, checks queued/running commands, updates changed fields and increments revision, then returns `serialize_run`. Preserve the exact decisions and order.
- `world/runs/urls.py` has `app_name = "runs"`; `config/urls.py` includes it at `api/runs/` with namespace `runs`. Replace only the collection and Sandbox-settings direct patterns with `include("world.runs.setup.urls")`. The child URLconf must not add its own `app_name` or namespace. It declares the existing names `list` and `sandbox-settings`; prove the composed reverse/resolve results in tests. Keep detail/resolve/advance/pause/resume/command routes in the current URL module.
- Current patch references to the creator are exactly: `world/test_openapi_contract.py::OpenApiResponseContractTests.mock_create_conflict` (positive injected `DecisionError` path, expected 409), `world/people/tests/test_roster_validation.py::test_validation_endpoint_accepts_125_person_preflight_without_creating_run` (negative no-create invariant), and `world/scenarios/tests/test_capacity_study_scenario.py::test_invalid_capacity_inputs_are_rejected_before_create_run` (negative no-create invariant). Update each to patch `world.runs.setup.views.create_run`; test outcomes must demonstrate that the moved module global is the lookup used by the endpoint.
- `world/runs/tests/test_run_configuration_api.py::RunConfigurationApiTests` covers list/detail, create variants/defaults, ratio roster and room validation, custom schedules, schema-readiness error, and Sandbox-setting creation/update lifecycle. `RunSandboxSettingsLeaseConcurrencyTests` separately proves a settings request waits behind an in-flight lease renewal. Keep independent validation, privacy, transaction, lease, queued-command, revision, history-baseline, OpenAPI and route cases; no duplicate assertion is removed unless a stronger same-route application journey replaces it and retains every distinct contract.
- `world/test_openapi_contract.py` already inventories every URL/method/name by resolving and reversing each route, and tests create/settings success/error response schemas. No OpenAPI schema edit is expected because the path/method/response contracts are unchanged.

## Plan custody

The prior `.agents/plans/api-frontend-tooling-test-capability-jit.md` is fully delivered on this exact main: its 27-file audit, app-shell test additions, safe test consolidations, four-plan reconciliation and current four-context CI findings are present in the tracked tests/docs/CI. Its durable manager merge-gate policy is in `.agents/docs/collaboration/pr-testing-and-integration.md`. Retire that completed JIT in this first successor plan commit and update its only inbound link in `scenario-definition-and-authoring-jit.md` to point to this Run setup JIT for the current Run-create/settings slice. Keep the broader scenario, manager-dashboard, OpenAPI and React plans because they retain future/mixed scope. Do not touch the manager-owned decomposition parent/map or change ADRs.

## Tasks

### Task 1: Establish and review the exact-base JIT

**Files:**
- Create: `.agents/plans/run-setup-http-boundary-jit.md`
- Modify: `.agents/plans/scenario-definition-and-authoring-jit.md` (retarget the stale inbound link)
- Delete: `.agents/plans/api-frontend-tooling-test-capability-jit.md` after verifying the custody evidence above

**Consumes:** Exact source/test map above, base `c1874560f9eb152f689c9e206804c68f3bedb93b`, accepted ADR-0003 and ADR-0051.

**Produces:** One committed, source-grounded JIT with explicit URL namespace composition, test patch lookup, behavior preservation, bounded validation, plan-custody decision and stop conditions.

- [ ] Confirm old JIT scope/delivery and inbound links against exact base; preserve the four broader plans and all unresolved scope.
- [ ] Self-review each route and test claim against exact source and existing assertions; run link/diff validation.
- [ ] Commit the JIT/custody update and obtain a fresh independent exact-plan PASS before source/test edits.

### Task 2: Move the collection and Sandbox-settings HTTP handlers

**Files:**
- Create: `world/runs/setup/__init__.py`
- Create: `world/runs/setup/views.py`
- Create: `world/runs/setup/urls.py`
- Modify: `world/runs/urls.py`
- Modify: `world/runs/views.py`

**Consumes:** Task 1's reviewed exact-source boundary.

**Produces:** Setup-owned views and URL patterns composed under the existing `runs` namespace, with the same routes and collaborators.

- [ ] Move `run_list` (both GET and POST) and `run_sandbox_settings` to `world.runs.setup.views` without changing branches, decorators, error handling, query ordering, transaction scope, lock/fence checks, persistence or payloads. Do not move or alter other Run views.
- [ ] Add the child `world.runs.setup.urls` patterns named `list` and `sandbox-settings`, without an extra app namespace; include that URLconf from `world.runs.urls` and keep every other route unchanged.
- [ ] Remove only imports from `world.runs.views` that become unused after the move. Preserve shared imports still used by detail/command views.
- [ ] Update the three audited creator patches to the actual new module global. Keep the conflict test as positive interception evidence and preserve both no-create assertions.
- [ ] Use the existing client/reverse/OpenAPI tests to verify both named routes resolve to the moved handlers and preserve methods/status/JSON. Do not add a route-shape test that merely locks implementation structure.

### Task 3: Validate behavior, patch lookup and route contracts

**Files:**
- Test: `world/runs/tests/test_run_configuration_api.py`
- Test: `world/test_openapi_contract.py`
- Test: `world/people/tests/test_roster_validation.py`
- Test: `world/scenarios/tests/test_capacity_study_scenario.py`

**Consumes:** Task 2 endpoint move.

**Produces:** Passing focused setup, patch-lookup, namespace and OpenAPI contract coverage with independent final-diff review.

- [ ] Reassess the existing named setup tests for real duplicates before consolidation. Keep reception capacity and cleaning duration contracts distinct; keep invalid values distinct from partial updates; keep live lease, queued command and in-flight lease renewal tests distinct; keep revision, freeze, not-found, schema guard, ratio roster and OpenAPI schema tests.
- [ ] Verify the OpenAPI conflict request patched at the new lookup returns its expected 409. Verify invalid run-create inputs patched at the new lookup do not invoke the creator; verify the roster-preflight no-create invariant patches the same actual creator definition.
- [ ] Run focused tests with the owner worktree runner: `python tools/run.py worktree-python -- manage.py test world.runs.tests.test_run_configuration_api world.people.tests.test_roster_validation world.scenarios.tests.test_capacity_study_scenario world.test_openapi_contract`.
- [ ] Run `python tools/run.py worktree-python -- python tools/check_openapi_contract.py`, `python tools/run.py worktree-python -- python manage.py check`, compile the changed Python modules and `git diff --check`. Let the staged pre-commit hook run its full local gate; do not bypass it.
- [ ] Demonstrate a targeted, reversible failure for the moved creator lookup using the OpenAPI conflict test, then restore the source and verify green. Do not call a provider or run the simulation.
- [ ] Obtain fresh independent exact-diff review after tests. Fix and revalidate/re-review any finding; hand the exact commit chain and base, route/patch scope, test results, review result and resource disposition to the manager. Do not create a per-batch PR.

## Stop conditions

- Stop and report exact evidence if the existing parent URL namespace cannot compose setup URLs as `runs:list` and `runs:sandbox-settings` without changing public reverse names or paths.
- Stop and coordinate with the manager if an actual patch lookup cannot be moved to the new creator definition while retaining meaningful interception tests in the three audited callers.
- Stop if preserving the settings transaction/lease/command/revision behavior requires changing service, model, migration or Run command code.
- No live Run, provider/model request, schema change, endpoint contract change, OpenAPI schema update, or work in the excluded Run command/advance and engine/service/decision/provider surfaces.
