# OpenAPI API-contract JIT plan

- Status: delivered implementation plan retained through later API/test maintenance; this is not an active OpenAPI implementation assignment
- Current review base: `main@34a9dd7282e5a32aabe26caffafafbc172b18ed0`. The original implementation audit at `cec4b6ec66ae25198a0cde0e5fd40963425636c3` and its listed PR ancestry are historical. Reconfirm operation inventory and drift tests before changing the maintained contract.
- Scope: document the existing Django API's request, response, error and authentication contracts, and make representative implementation/schema drift fail CI. The manager-dashboard completed queue rows use their own compact `{work_item, verified_at?}` shape and must not be conflated with open `DashboardQueueItem` rows.
- Implementation preserves application behavior, dependency surface beyond the two focused validation packages, React transport/runtime guards, database behavior, Runs, and provider behavior; only the OpenAPI contract/check tooling is added.

The schema/checker/representative contract suite were delivered by the OpenAPI implementation PR. This document is retained as the implementation plan and compatibility rationale; it is not a new schema implementation assignment. Exact-main follow-up evidence at `34a9dd7282e5a32aabe26caffafafbc172b18ed0` includes `docs/api/openapi.yaml`, `tools/check_openapi_contract.py`, `world/test_openapi_contract.py`, the route inventory drift check, and manager-dashboard completed-row validation. The repository's current PR workflow invokes the checker and then Django tests, and separately runs the Vitest and tools pytest suites. The historical source inventory and acceptance steps below remain the original design and should be refreshed before any new contract change. OpenAPI type generation and framework migration remain deferred.

## Current contract inventory

### Manager-dashboard completed work rows

PR #301 changed manager-queue completion parsing to emit compact completed summaries. The source at this base (`tools/roadmap_dashboard.py`) constructs each completed row with `work_item` and `verified_at`; the maintained dashboard TypeScript contract treats `verified_at` as optional. These rows do not contain open-work fields (`status`, `why_it_matters`, `next_action`, or `clears_when`). The OpenAPI `manager_queue.completed.items` schema must therefore describe a compact completed-summary object, distinct from `DashboardQueueItem`. The existing contract test's empty `completed` array cannot exercise its item schema. Add a realistic nonempty completed row and validate the dashboard response against OpenAPI so the current incorrect reference fails.

The API is a set of Django function views returning `JsonResponse`; there is no Django REST Framework or schema-generation package installed. `config/urls.py` currently exposes the operations below on this base. PR #293 is merged and its sandbox-settings operation and cleaning-duration fields are part of the current contract:

| Path | Method | Request and success contract | Error/authentication observations |
| --- | --- | --- | --- |
| `/api/health/` | GET | service, database, engine and schema status | 503 with unavailable/schema state when migrations cannot be read or are pending |
| `/api/manager-dashboard/` | GET | allowlisted structured coordination snapshot | 404 unless `DEBUG` and loopback remote address; other methods return 405; `Cache-Control: no-store` |
| `/api/codex/` | GET | catalog ID/version and typed catalog definitions | no endpoint auth decorator |
| `/api/staff-roster/validate/` | POST | JSON object parsed as `StaffRosterValidationRequest`; roster coverage result | 400 `invalid_request` with message on malformed/invalid body; explicitly CSRF-exempt |
| `/api/decision-providers/` | GET | default provider and live provider readiness catalog | readiness fields can vary with local provider/credential state |
| `/api/scenario-configuration/` | GET | supported scenarios and sandbox defaults/options | values evolve with scenario configuration |
| `/api/runs/` | GET, POST | list up to 50 newest runs; create accepts scenario/provider/population/seed/settings/roster fields including `guest_room_cleaning_seconds` (300/600/900; default supplied by scenario configuration) and returns serialized run with 201 | create has structured 400/409/502 errors; explicitly CSRF-exempt |
| `/api/runs/{run_id}/` | GET | serialized run | 404 `not_found`; CSRF-exempt although read-only |
| `/api/runs/{run_id}/sandbox-settings/` | POST | accepts `guest_room_cleaning_seconds` (integer 300/600/900), returns serialized run | 400 invalid JSON/unsupported value; 404 missing run; 409 `run_settings_frozen` outside READY; CSRF-exempt |
| `/api/runs/{run_id}/events/` | GET | bounded event page; `limit` 1-100 and optional `before_sequence` | 400 `invalid_request`, 404 missing run |
| `/api/runs/{run_id}/people/{person_code}/` | GET | person projection, with `history=bounded` supported | 400 for unsupported history selector; 404 missing person/run; CSRF-exempt |
| `/api/runs/{run_id}/people/{person_code}/history/{stream}/` | GET | paginated `decisions`, `activities`, or `events` records and stream-specific cursor | 400 invalid stream/query/cursor, 404 missing person |
| `/api/runs/{run_id}/people/{person_code}/state-at/` | GET | as-of location/activity plus coverage and known/unknown reason | required `at`, optional `through_sequence`; 400 invalid cursor/time, 404 missing run/person |
| `/api/runs/{run_id}/resolve/` | POST | provider resolution object, status 200 or 202 while awaiting provider | missing run 404; decision/provider errors use `_error`; CSRF-exempt |
| `/api/runs/{run_id}/advance/` | POST | advance result including possible `no_future_work` | missing run 404 and structured errors; CSRF-exempt |
| `/api/runs/{run_id}/pause/` | POST | run ID/status | missing run 404; CSRF-exempt |
| `/api/runs/{run_id}/resume/` | POST | accepts optional `observation_end_seconds`; returns ID/status/time/end | missing run 404, structured validation/conflict/provider errors; CSRF-exempt |

The common application error body from `world.views._error` is `{error, message}`. Request parse/validation failures generally use `{error: "invalid_request", message}` and 400; missing resources use `{error: "not_found"}` and 404. `_error` maps provider/authentication codes to 502, invalid request/provider/configuration/fixed-provider codes to 400, and other domain conflicts to 409. Django-generated 405 responses are a separate framework shape and need to be recorded rather than assumed to use this JSON envelope.

Authentication is currently not enforced by the run/catalog/history routes: Django's session/auth middleware is installed but views do not require a logged-in user. Several mutation views are explicitly `csrf_exempt`. `manager_dashboard` is a distinct local-only contract guarded by both `DEBUG` and loopback address. `README.md` states the server is not production-ready and assumes loopback binding; the documented development command binds `127.0.0.1:8011`, `ALLOWED_HOSTS` defaults to loopback names, and Vite proxies `/api` to that endpoint. Document these boundaries as-is; do not imply that OpenAPI security declarations create or improve enforcement.

The current React code has manually authored interfaces and runtime shape guards in `frontend/src/app/simulationApi.ts` / `simulationTypes.ts` for run list/create/detail, provider and scenario reads, advance/resolve/pause/resume, person detail, paginated history and as-of state. The manager dashboard has a separate manual `DashboardSnapshot` validator/client in `frontend/src/dashboard/dashboardApi.ts` / `dashboardTypes.ts`. Some successful types remain deliberately broad (`unknown`, generic records, optional fields); the schema plan must expose rather than silently narrow these gaps.

PR #293 merged at `1760e1c2b53f9543e58ff8dc57b3d88718aa6a98`. Current code includes `POST /api/runs/{run_id}/sandbox-settings/`, `guest_room_cleaning_seconds` in run creation/list/detail serialization, scenario default/options, and the manual React types/client. The endpoint accepts supported values 300/600/900, row-locks the Run, returns the serialized run while READY, returns 404 if missing and a specific 409 `run_settings_frozen` after READY, and is CSRF-exempt. These existing behaviors must be represented in the maintained contract and checked against actual endpoint responses.

## Approach decision for implementation

Recommend a maintained OpenAPI 3.1 YAML document as the initial explicit contract, paired with executable Django contract tests and generated TypeScript types as a later consumer step. Keep endpoint behavior and the current React fetch wrappers unchanged in the schema slice. Current views hand-parse JSON and construct payload dictionaries, and the project has neither DRF serializers nor schema metadata. DRF Spectacular is specifically a DRF schema generator, so adopting it directly would require an unassigned framework conversion. Django Ninja generates schema from typed operations/Pydantic schemas, but routing the existing API through Ninja would likewise change request parsing, validation errors, status behavior, and potentially auth/CSRF semantics. Neither is a drop-in generator for the current code.

Schema-first maintenance is the smallest behavior-preserving first step, but it is not self-validating: contract tests must make the maintained document drift visible. Generate TypeScript declarations from the OpenAPI source with `openapi-typescript` only after the spec and contract tests stabilize; preserve the existing hand-written request functions, error handling and runtime boundary guards unless a separately scoped client migration is approved. This avoids coupling this API-contract slice to replacement of the current client.

Alternatives to revisit only with evidence:

1. Incremental typed schema metadata/Pydantic response models on the current Django views, followed by OpenAPI emission. This can reduce duplicate declarations but requires a deliberate model for every branch/status/error and may still leave handwritten view behavior out of sync.
2. Port API operations to Django Ninja or DRF plus drf-spectacular. This offers code-driven schema and request validation, but is a framework/API semantics migration and must be separately justified and gated against current behavior.
3. Maintain OpenAPI and React types independently. Reject as the default because it duplicates the contract without an enforceable drift check.

## Implementation sequence

1. Rebase this JIT on exact current `main` and inventory every route again, including the merged PR #293 additions. Compare URL methods, body/query parsing, explicit status/body branches, serializers, decorators, middleware, CSRF policy and local serving setup. Confirm the Run field in create/list/detail and scenario configuration against current source.
2. Add a versioned OpenAPI 3.1 document under the repository's API-contract docs home (prefer `docs/api/openapi.yaml`). Include every API route/method, path/query/body parameter, success status/body, explicit error status/body, `application/json`, common Django 405 behavior, and security declarations that accurately say the normal API currently has no authentication requirement. Mark manager-dashboard access as loopback + `DEBUG` operational restriction in descriptions/extensions; OpenAPI cannot enforce that condition.
3. Model contracts from observable payloads, not Django database models. Use reusable components for common `Error`, `RunSummary`, `SimulationRun`, `PersonDetail`, event/history page, provider/scenario and dashboard shapes. Preserve nullable vs optional fields, finite status enums only when source guarantees them, and intentionally open dictionaries such as event payloads/catalog terms. Document 200/201/202 and 400/404/409/502/503 distinctions explicitly. Record 405 as Django's generated response shape/status.
4. Add focused Django contract tests for representative branches: successful run creation/list/detail; invalid create body and domain conflict; successful sandbox-settings POST and its serialized cleaning-duration field; invalid setting, missing run and frozen-run conflict where not already meaningfully covered; 202 waiting-provider resolve; history cursor validation and 404; as-of known and unknown projections; health unavailable; roster validation; and dashboard local-only 404/405. Validate actual JSON responses from create and sandbox-settings against their corresponding OpenAPI schemas. Assert observed statuses and values so tests fail if route, serializer, or schema drifts independently. Avoid snapshots that merely pin generated code shape.
5. Pin compatible Python 3.10+ validator packages in `requirements.txt` (current hosted Django job uses Python 3.13): `openapi-spec-validator==0.9.0` and `openapi-schema-validator==0.9.0`, the latest stable releases found in current PyPI/docs research. Validate the document with `openapi_spec_validator.validate_spec` (or its documented reader API) and response payloads with the explicit `OAS31Validator`; verify exact imports/signatures against these versions at implementation time. Add a reproducible repository command, such as `python tools/check_openapi_contract.py`, and invoke it in the existing Django CI job before the full suite. Contract tests run in the existing Django suite. Do not treat spec parse validation as behavior drift coverage.
6. Keep generated TypeScript declarations as a separate additive output from `openapi-typescript`, which accepts YAML and can check whether generated types are current. If included, define the generation command and check committed output equals fresh output, then migrate only shared data type declarations while leaving handwritten transport/client functions intact. Otherwise leave type generation deferred and add no frontend runtime dependency.

## Representative CI boundary

- Schema parse/semantic validation: OpenAPI 3.1 validator/linter against the committed document; fail CI on invalid refs, operations, response content, or unsupported schema features.
- Server drift: focused Django tests exercise representative success and error branches and validate real response JSON against the schema. Include the dashboard's local-only boundary and explicit 405 method contract.
- Route inventory: a focused Django test enumerates resolved URL patterns in `config.urls.urlpatterns` (excluding `/admin/`), normalizes Django path converters to OpenAPI `{parameter}` paths, and compares path coverage to the spec. Check the declared methods against the actual view method allowlist (or an explicit route/method inventory tied to each resolved callback) and assert each route resolves/reverses; report missing/extra path-method pairs. The check must fail when a URL operation is added, removed, renamed or loses an advertised method, rather than comparing one checked-in list to itself.
- Full Django suite: required because endpoint/API contract source tests and code-facing expectations change; run `python manage.py test --parallel 4` per current repository gate. Frontend source stays unchanged unless generated type adoption is expressly in the accepted implementation scope; if it changes, run `npm test`, `npm run typecheck`, `npm run lint`, and `npm run build`.
- Hosted PR checks: both static required contexts, `Django tests` and `Frontend checks`, must pass on the exact head. For docs-only schema setup before contract tests are introduced, run the schema validator and doc/link checks locally and explain why application behavior tests do not apply.

No DB migration, schema change, Run creation/advance/resolve, provider/model call, or live local simulation endpoint is needed to author or validate this schema. Endpoint contract tests use isolated Django test infrastructure only.

## Acceptance criteria

- Every exact-current-main API path/method has an explicit OpenAPI operation and a declared request/success/error contract, including authentication/CSRF and dashboard boundary semantics. Include merged PR #293's sandbox-settings route, Run cleaning-duration field and scenario setting options.
- Representative success and failure responses are validated against their operation schemas; route additions/removals and schema invalidity fail CI for a meaningful reason.
- The schema preserves the existing API surface and status/error meanings. No endpoint, payload behavior, auth enforcement, client transport, simulation semantics, unrelated dependency, or runtime behavior changes are smuggled into this slice.
- React's existing manual client wrappers and runtime validators remain compatible. If a generated type artifact is included, generation is reproducible and CI checks freshness.
- Full local/hosted gates and independent exact-head review pass before PR handoff; keep draft PR title and description accurate as work changes. Title/body-only edits skip test jobs in the current workflow.

## Validation and handoff

- Before implementation: refresh this plan against exact current main and obtain independent exact-plan review.
- Implementation: run the schema validator, route inventory and focused contract tests; full Django suite with `--parallel 4`; frontend checks only if frontend files change; applicable docs/link checks; `git diff --check`.
- Review: fresh read-only independent review of exact final diff; address findings inside the same goal and re-review changed head.
- Publish a draft PR to `main` with an accurate title/body and no run IDs or head hashes in the description. Keep draft until applicable local validation, independent review and both hosted checks are green on one exact head; then hand the PR URL and live evidence to the manager. Do not merge.

## Source references

- [ADR index](../../docs/decisions/README.md) and [ADR-0001](../../docs/decisions/0001-use-a-django-react-and-mysql-stack.md).
- [OpenAPI roadmap item](../roadmaps/version-two/roadmap.md#future-work).
- [Django routes](../../config/urls.py), [Django API views](../../world/runs/views.py), [history views](../../world/history/views.py), [dashboard view](../../world/management/views.py), and [settings](../../config/settings.py).
- [React simulation client](../../frontend/src/app/simulationApi.ts), [simulation types](../../frontend/src/app/simulationTypes.ts), [dashboard client](../../frontend/src/dashboard/dashboardApi.ts), and [dashboard types](../../frontend/src/dashboard/dashboardTypes.ts).
- [Developer setup and safety boundary](../../README.md#local-development).
- [PR #293, merged at `1760e1c2`](https://github.com/HarleyBartles/survival-simulator/pull/293).
- [Django Ninja OpenAPI](https://django-ninja.dev/guide/openapi/), [DRF schema tooling](https://www.django-rest-framework.org/topics/documenting-your-api/), [drf-spectacular](https://drf-spectacular.readthedocs.io/en/stable/readme.html), and [OpenAPI Generator TypeScript Fetch](https://openapi-generator.tech/docs/generators/typescript-fetch/).
- [OpenAPI spec validation](https://openapi-spec-validator.readthedocs.io/en/latest/), [OpenAPI schema/instance validation](https://openapi-schema-validator.readthedocs.io/en/latest/), and [openapi-typescript CLI and freshness check](https://openapi-ts.dev/cli).
- Current package compatibility/release evidence: [openapi-spec-validator 0.9.0](https://pypi.org/project/openapi-spec-validator/), [openapi-schema-validator 0.9.0](https://pypi.org/project/openapi-schema-validator/).
