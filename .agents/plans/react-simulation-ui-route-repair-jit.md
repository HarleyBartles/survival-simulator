# React simulation UI contract and routing repair JIT

## Status and authority

This is the current-base implementation plan for the assigned UI repair. It authorizes only the user-facing React/API contract and route changes described here, their behavior tests, and verification. It does not authorize simulation mechanics, persisted schema, new provider behavior, live Runs, or weakening runtime API validation. The plan is based on exact `main@699c283d41a2996c5e675d92c57826ce5bd12f5b`; refresh the plan and review if main changes before publication.

## User-visible problems and source-grounded causes

The setup form receives two valid backend responses that the frontend currently rejects:

1. `GET /api/decision-providers/` returns `default_provider` and provider objects with `code`, `label`, `default`, `status`, and `action`; System One also returns readiness details such as `version`, `model`, `expected_context_tokens`, `output_reserve_tokens`, `fallback_ready`, and optionally `loaded_context_tokens`. `frontend/src/app/simulationApi.ts::isProvider` instead requires `id`, `readiness`, and `supported`. The server does not emit those fields. `listDecisionProviders()` throws the shared invalid-response error, leaving the provider selector without choices.
2. `GET /api/scenario-configuration/` emits `person_count`, `guest_count`, and `staff_count` for each scenario; nullable counts are intentionally serialized as JSON `null` for the ordinary and ratio-scaled scenarios. `isScenario` accepts null for `person_count` only, and rejects null `guest_count` or `staff_count`. `getScenarioConfiguration()` then fails, leaving scenario, cook-slot, preparation-time, cleaning-time, and reception-capacity choices empty.

Both failures are frontend/backend shape mismatches. Keep runtime validation strict by modeling the current response fields and their actual nullability, and retain negative cases for missing required fields and malformed values. Do not invent IDs/readiness flags or substitute client-side choice lists.

## Route and state audit

At the audit base, `frontend/src/App.tsx` serves `/` as Simulation and `/dashboard` as Manager Dashboard. `/simulation` reaches the wildcard redirect to `/`; it does not directly serve the Simulation page. Dashboard Stages and Sessions are React button state inside `ManagerDashboard`, so they have no distinct URL and refresh cannot retain a chosen section. The existing default dashboard section is Stages.

The setup controls are Run selection, provider, scenario, person count, optional staff-bedroom count and time-sharing setting, cook slots, meal preparation duration, room-cleaning duration, reception capacity, seed, and New simulation. After Run selection, the UI exposes run pause/resume, advance/resolve/playback, floor/person selection, history paging and Run-owned cleaning/reception settings. App startup reads Runs, provider catalog and scenario configuration; the dashboard reads one structured manager snapshot. Mutations create Runs, update the allowed READY Run settings, advance, resolve, pause/resume, and fetch person/run/event history. The API client centralizes response parsing in `simulationApi.ts`; dashboard parsing is isolated in `dashboardApi.ts`.

Loading and API failures are visible through the shared startup alert and disabled setup controls; dashboard loading/error and source-freshness/warning states are already rendered. Retain these behaviors. The manager dashboard remains a read-only GET consumer with its existing 30-second refresh. The top-level App shell and its single Run playback controller remain mounted across routes.

## Accepted contracts

- Keep `/` and add `/simulation` as a direct Simulation alias. Keep `/dashboard` useful by redirecting it to the current default Stages view at `/dashboard/stages/`.
- Add directly addressable, refreshable `/dashboard/stages/` and `/dashboard/sessions/` routes with link navigation, clear active-section semantics, keyboard-visible focus, and the existing Stages/Sessions content.
- Keep the manager dashboard query, loading/error states, freshness, source warnings, queue and questions in one shared route layout. Route changes must not cause simulation API mutations or add another playback scheduler.
- Align provider and scenario runtime validators and TypeScript types with the exact current Django response contracts. Continue rejecting malformed required data. `null` is accepted only for fields the backend declares nullable.
- Preserve current simulation request methods, payloads, error handling, retry policy and API paths. No backend/OpenAPI changes are planned unless the implementation audit finds a real server contract defect.

## Implementation and evidence sequence

1. Obtain fresh exact-base plan review before changing application or test source.
2. Add falsifiable parser and rendered-setup tests using complete, realistic response values from the current Django provider/scenario endpoints. Prove the provider and scenario cases fail against the current validators, then fix the runtime schema/types and show the real provider, scenario, cook-slot, prep-time, room-cleaning and reception choices render. Retain negative assertions for malformed provider and scenario records.
3. Add nested dashboard routes under the existing App shell. Replace view-state buttons with semantic route links. Preserve `/dashboard` as a Stages redirect and `/simulation` as a Simulation alias; retain `/` and wildcard behavior. Keep one dashboard query owner and one playback controller.
4. Extend App-shell and dashboard behavior tests for direct entry at each requested path, route navigation/refresh semantics, active links, the `/dashboard` default redirect, `/simulation` alias, dashboard query reuse/read-only calls, and simulation playback continuity. Keep tests focused on user-visible outcomes, not route declaration/file shape.
5. Run frontend tests, typecheck, lint and production build. Run focused backend tests only if backend contract source changes. Use an isolated loopback port and mocked browser API responses for direct-route and refresh smoke evidence; do not create or mutate a shared live Run or invoke a decision provider/model.
6. Obtain fresh independent exact-head review, fix findings and re-review. Publish one draft PR with final title/body before CI; keep metadata frozen after CI begins. Own required hosted checks to green, then hand off for serialized integration.

## Acceptance

- The current Django provider catalog and scenario configuration pass the strict frontend parser, and every valid setup option is populated. Malformed versions still fail at the API boundary and remain visible as errors.
- Tests fail on the confirmed old provider/scenario mismatches and pass after schema-alignment fixes. No fake or placeholder choices are used.
- `/`, `/simulation`, `/dashboard`, `/dashboard/stages/`, and `/dashboard/sessions/` all have tested behavior. The latter two work on direct load/refresh; `/dashboard` opens the existing default Stages view.
- Dashboard section navigation is semantic, keyboard accessible, and retains source warning/freshness content. The single dashboard GET observer refreshes at the existing interval; dashboard routes never send Run/provider mutations.
- Navigating among Simulation and dashboard routes preserves the App shell, active Run state, and one playback controller.
- The complete frontend suite, typecheck, lint, build, browser direct-route smoke, independent exact-head review, and required hosted checks pass. Any application test omitted is justified by unchanged backend scope.
- ADR-0001's Django/React/TypeScript boundary and ADR-0051's Run-owned immutable settings remain satisfied. No ADR change is indicated unless the source audit finds a durable contract conflict.

