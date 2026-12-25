# V3 API-Owned Run Creation Defaults Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the v3 Run API the sole owner of creation defaults and validation, while preserving explicit caller intent and safe replay across default changes.

**Architecture:** Accept optional, typed `start`, `settings`, and provider overrides at the existing API. Resolve and validate them once in the API, persist the effective configuration, and return it. Idempotency fingerprints the normalized explicit intent for new requests with a versioned domain separator; retries with the same intent return the original Run without resolving current defaults again. Keep compatibility for keys created under the prior unversioned effective-configuration fingerprint.

**Tech Stack:** Django, dataclass start/settings contracts, MySQL idempotency constraints, MCP stdio adapter, React/TypeScript API client, OpenAPI, pytest and Vitest.

**Execution Strategy:** `executing-plans` - API resolution, UI and MCP adapters, and replay semantics form one user-visible creation contract and must be reviewed together.

**Spec:** [ADR-0076](../../docs/decisions/0076-api-owned-v3-run-creation-defaults.md), [ADR-0072](../../docs/decisions/0072-idempotent-local-mcp-run-creation.md), [ADR-0074](../../docs/decisions/0074-local-mcp-application-control.md), [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md), [ADR-0054](../../docs/decisions/0054-curated-versioned-scenario-definitions.md), [ADR-0075](../../docs/decisions/0075-v3-run-scoped-meal-durations-and-timed-eating.md), and [v3 roadmap](../roadmaps/version-three/roadmap.md).

## Global Constraints

- The API is authoritative for defaults, type/range validation, scenario selection, provider selection, and effective configuration.
- Create persists initial Run state only; it does not start or advance the Run, resolve choices, or call a provider.
- Callers transmit only explicit overrides; absent values stay absent through the MCP and UI adapters.
- Same-key, same-intent retries return the originally persisted Run and effective configuration even when server defaults change; changed intent returns 409 and never creates a second Run.
- Preserve compatibility for existing keyed Runs created with the current effective-configuration hash.
- Persist random seed selection in the Run; an omitted seed preserves the UI's current blank-means-random behavior.
- Preserve the current UI's guest-scaled restaurant table default in the API so the move of default ownership does not change that UI behavior.

## Review Focus

- A retry with omitted fields after defaults change must return the original Run, not conflict or silently create with new values.
- An explicit override changed under the same key must conflict without a second Run.
- A new explicit-intent fingerprint must never be interpreted as a legacy effective-configuration fingerprint.
- A legacy keyed request must still reconcile against the effective configuration stored on its Run.
- API, UI, and MCP must not resolve the same defaults independently or send UI-computed defaults as overrides.
- Validation errors must not persist partial Runs, and a concurrent keyed retry must not create duplicate Runs.

### Task 1: Make API creation accept explicit partial intent and resolve defaults

**Files:** `world/runs/setup/views.py`, new focused creation-contract module under `world/runs/setup/`, `world/v3/hotel.py`, `world/v3/persistence.py`, `world/runs/tests/test_run_configuration_api.py`, `docs/api/openapi.yaml`.

**Interfaces:** The POST body accepts optional `start` and `settings` objects, optional `provider`, and only known fields within each object. The API resolver returns validated `HotelStart`, `HotelSettings`, provider, normalized explicit intent, and intent fingerprint. Defaults include first-hotel start time, 12 guests, four cooks, two housekeepers, current meal and room-cleaning defaults, provider catalog default, guest-scaled restaurant tables, and a generated seed when omitted.

- [x] Add tests for an empty request, partial start/settings overrides, all existing explicit overrides, strict unknown/wrong-type rejection, and persisted effective settings in the response.
- [x] Add a failure-first test that changes API defaults between a same-key retry and proves the retry returns the original Run and effective configuration.
- [x] Add a failure-first changed-override retry test proving 409 and one persisted Run.
- [x] Add replay coverage for legacy effective-configuration fingerprints and concurrent same-key requests.
- [x] Implement one API-side resolver that uses existing domain validation and supplies all effective values; keep request parsing and response projection in the existing API path.
- [x] Update the setup response and OpenAPI request schema to describe defaults and partial request objects without adding defaults to the MCP tool implementation.
- [x] Run the focused run-creation API tests and verify no partial Run is persisted on invalid input.

### Task 2: Keep MCP creation as a typed intent adapter

**Files:** `world/mcp/server.py`, MCP server tests for create/reconcile behavior.

**Interfaces:** `create_run` continues to require only its idempotency key; every start and setting argument is optional and typed. It submits only non-`None` caller values, omits the provider when not explicitly chosen, and uses the exact same partial payload and key for retry/reconciliation.

- [x] Add tests proving default MCP creation sends no setup-resolved values and a same-key retry keeps the original partial payload after setup defaults change.
- [x] Add a test proving a changed override is reported as conflict and no duplicate Run is reported.
- [x] Remove local setup/default/range resolution from `create_run`; retain setup reads as a separate discovery tool.
- [x] Keep the current tool argument names and types; only relax `guest_count` to optional because the API now supplies its default.
- [x] Run focused MCP server and API adapter tests.

### Task 3: Send only explicit UI overrides and reuse keys after ambiguous failure

**Files:** `frontend/src/App.tsx`, `frontend/src/app/simulationApi.ts`, `frontend/src/app/simulationApi.test.ts`, `frontend/src/appShell.test.tsx`.

**Interfaces:** `V3RunCreateRequest` accepts partial start/settings and optional provider. UI state uses setup values for display, but submits only user-selected values that differ from or override the server defaults. A pending creation stores its idempotency key and exact intent in session storage; retrying the same intent reuses both, while changing intent creates a new key. Clear the pending item only after a definitive response or successful reconciliation.

- [x] Add client tests for omitted-default requests, explicit settings/provider overrides, same-intent retry after network failure, changed form producing a new key, and setup parsing after the scenario version advances to 6.
- [x] Update UI creation to omit default scenario/start/provider/settings, including the API-owned guest-scaled table count and random seed selection.
- [x] Add `Idempotency-Key` to UI creation and retain the exact pending intent across ambiguous network failure.
- [x] Keep setup data for presenting available options and default field values; accept a non-empty scenario version without hard-coding the current version; do not make the UI resolve effective API configuration.
- [x] Run Vitest, frontend lint, and frontend build checks.

### Task 4: Align durable contracts and close out the slice

**Files:** `docs/decisions/0072-idempotent-local-mcp-run-creation.md`, `docs/decisions/0076-api-owned-v3-run-creation-defaults.md`, `docs/decisions/README.md`, `docs/api/openapi.yaml`, `.agents/roadmaps/version-three/roadmap.md`, this plan.

- [x] Add ADR-0076 amending ADR-0072 with API-owned defaults, normalized explicit intent fingerprints, replay across default changes, and legacy-hash compatibility.
- [x] Update the OpenAPI schema and generated/checked client contract to match optional request objects and fields.
- [x] Update the Stage 6 roadmap row to record merged receptionist volunteering PR #391 and leave its bounded live validation status explicit.
- [x] Verify the API persists and returns effective configuration, and the UI/MCP preserve partial intent and consume the API receipt, including the current 300-second preparation and 600-second eating defaults.
- [x] Run focused API/MCP/UI checks, the full Django suite, and Tools pytest. Hosted checks remain gated on publication of the final head.
- [ ] Obtain fresh independent exact-head review, address findings, publish a draft PR, then make ready and merge only after all four required contexts pass.

## Stop Conditions

- Stop if a caller cannot preserve and replay the exact explicit intent after an ambiguous API result.
- Stop if compatibility for existing idempotency keys cannot be derived from their persisted effective Run configuration.
- Stop if the API cannot own the current UI guest-scaled table behavior without a new unresolved product choice.
- Do not add a schema migration unless the persisted Run cannot safely retain and return the required effective configuration and idempotency intent.
