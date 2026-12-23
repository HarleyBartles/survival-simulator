# V3 versioned first-hotel start implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Give new v3 first-hotel Runs one stable curated scenario code and a persisted versioned manifest that identifies the recipe used to create them.

**Architecture:** Extend the existing typed scenario catalog with the v3 `first_hotel` product preset. The v3 setup API advertises that preset, the creation route accepts only the advertised v3 start, and Run creation persists the existing `ScenarioManifest` independently from the v3 bootstrap ruleset. Historical Runs remain unversioned when they have no saved manifest.

**Tech Stack:** Django, Pydantic scenario catalog, MySQL JSON fields, OpenAPI, React/TypeScript, pytest/Vitest.

**Execution Strategy:** `executing-plans` - one owner can make the tightly coupled catalog, API, persistence and setup UI changes in sequence; a fresh independent whole-branch review follows.

**Spec:** [ADR-0054](../../docs/decisions/0054-curated-versioned-scenario-definitions.md), [ADR-0051](../../docs/decisions/0051-first-class-sandbox-settings.md), and roadmap capability #3.

## Global Constraints

- Use stable scenario code `first_hotel` and definition version `1`; keep `Run.bootstrap_ruleset` as a separate generation identity.
- Persist the effective Sandbox settings as they are today; do not add a generic scenario-factor language.
- Do not infer a manifest for any existing Run, and do not change historical scenario values or saved Run data.
- Expose only a product start through the public v3 setup/create endpoints; tooling, fixture and study presets remain hidden there.
- Do not add bootstrap history, arrivals, reception service, accommodation behavior, provider calls, or a schema migration in this slice.

## Review Focus

- Unknown, tooling-only, and malformed start codes must return HTTP 400 before creating a Run; test both and verify no row was created.
- Two new Runs with different seeds must retain the same scenario code and definition manifest while preserving different effective seed values and otherwise equal effective settings.
- Old v3 Runs with null manifests must remain readable and unversioned after adding `first_hotel` to the catalog.
- The setup client must reject malformed or unsupported setup schema versions rather than silently constructing an unpinned Run.
- The scenario manifest version must not be substituted for `bootstrap_ruleset` or the existing v3 configuration contract.

## Task 1: Define the curated v3 first-hotel preset

**Files:**
- Modify: `world/scenarios/contracts.py`
- Modify: `world/scenarios/catalog.py`
- Modify: `world/v3/hotel.py`
- Test: `world/scenarios/tests/test_scenario_catalog.py`
- Test: `world/runs/tests/test_run_configuration_api.py`

**Interfaces:** Add `ScenarioName.FIRST_HOTEL = "first_hotel"`, a product/setup preset version `"1"`, and a setup projection containing `{code, label, version}`. Keep the existing first-hotel start time, roster defaults and settings options.

- [x] Write `test_first_hotel_preset_is_product_setup_definition` to assert the exact code, label, version, purpose and setup visibility; write `test_v3_setup_exposes_versioned_first_hotel_identity` to assert the exact identity object and schema version `2`.
- [x] Run those tests and confirm they fail because the preset and setup identity do not exist.
- [x] Implement the typed preset and setup projection without exposing any tooling preset.
- [x] Run the catalog and setup tests.

## Task 2: Pin the scenario identity when creating a v3 Run

**Files:**
- Modify: `world/runs/setup/views.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/projections.py`
- Test: `world/v3/tests.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`
- Test: `world/runs/tests/test_run_configuration_api.py`

**Interfaces:** The public v3 create route accepts the advertised `start.code` only. `create_run` resolves a catalog preset and persists `scenario_manifest_for_preset(preset)` on new product Runs. Existing internal test starts that have no catalog preset remain usable as isolated fixtures and do not acquire inferred manifests.

- [x] Write `test_v3_creation_persists_first_hotel_manifest_and_settings` to assert stable `Run.scenario == "first_hotel"`, manifest `{schema_version: 1, scenario_code: "first_hotel", definition_version: "1"}`, separate bootstrap ruleset, and effective settings.
- [x] Write `test_v3_create_rejects_unknown_or_tooling_scenario_without_run` to assert HTTP 400 and unchanged Run count for both inputs.
- [x] Write `test_existing_v3_run_without_manifest_remains_unversioned` to assert a preexisting v3 row with a null manifest stays null in detail output.
- [x] Run the new tests and confirm the product identity/manifest assertions fail on current code.
- [x] Implement public start validation and manifest persistence through the existing catalog and manifest helpers; add no migration.
- [x] Run the focused Django tests and verify historical reads remain unchanged.

## Task 3: Expose and enforce the setup contract in the client

**Files:**
- Modify: `frontend/src/app/simulationApi.ts`
- Modify: `frontend/src/app/simulationApi.test.ts`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/appShell.test.tsx`
- Modify: `docs/api/openapi.yaml`
- Modify: `docs/decisions/0054-curated-versioned-scenario-definitions.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`

**Interfaces:** V3 setup schema version `2` carries the scenario identity object. The client uses its stable code in create requests and its label in the existing start display. OpenAPI records the restricted v3 start code and the persisted Run manifest.

- [x] Update API validator tests to reject old/malformed setup versions and accept the exact version-2 first-hotel payload.
- [x] Update the setup UI to submit `first_hotel`; keep seed as a separate Run input.
- [x] Validate OpenAPI and frontend tests, typecheck and lint.
- [x] Update ADR-0054 consequences and the v2 feature map to record that new v3 starts pin scenario identity while older Runs without recipe evidence remain unversioned; the v3 roadmap already identifies this sub-slice and its limits.

## Verification and stop conditions

- Run the focused scenario catalog, manifest, setup/create API, v3 projection, and frontend setup tests; run frontend typecheck and lint.
- Confirm the local schema remains current and no migration was added.
- Stop if public setup cannot distinguish product presets from tooling/study definitions without duplicating catalog policy, or if manifest persistence would change the meaning of existing Runs.
- Review the final source diff against ADR-0054, ADR-0051 and v3 lifecycle ADRs; obtain a fresh read-only whole-change review and the four required exact-head hosted checks before integration.

## Ownership seams

- `world/scenarios/catalog.py`: typed preset identity and setup visibility.
- `world/v3/hotel.py` and `world/runs/setup/views.py`: advertised setup contract and public input validation.
- `world/v3/persistence.py` and `world/scenarios/manifest.py`: saved recipe identity, separate from bootstrap ruleset.
- `frontend/src/App.tsx` and `frontend/src/app/simulationApi.ts`: setup identity and create request.
- `docs/api/openapi.yaml`, ADR-0054, the feature map and v3 roadmap: durable public and planning contracts.
