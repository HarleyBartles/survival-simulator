# Stage 7 scenario version persistence JIT

Status: active implementation slice, refreshed after PR #339. Exact base: `fa62a271f24d01e3f0458e1f57d4b8a3974e80d1`. PR #339 extracts route selection into `world/movement.py` and adds focused movement tests; it does not change Run creation, scenario manifests, the Run migration graph, or Run detail serialization. PR #338's profiler provenance changes remain present in this base and do not overlap these contracts. The source audit and implementation contract below remain applicable on this base.

## Goal and boundaries

Persist the selected curated definition's stable code and version as strict evidence on each newly created Run, and expose that evidence on Run creation and detail readback. Preserve existing scenario construction, generated people/history, replay, `Run.scenario`, `bootstrap_ruleset`, schedule, typed roster and typed Sandbox fields. Historical rows without evidence remain explicitly unversioned. Do not infer a definition version for them.

This slice does not change scenario selection, RNG streams, generation rules, bootstrap behavior, Sandbox configuration, schedule or roster semantics. It adds no setup controls, ratio-profiler CLI support, study execution, live Run, or provider/model work. The definition version is distinct from `bootstrap_ruleset`; generator behavior remains governed by the latter. No mutable Run fields are copied into a second source of truth.

## Source contract

- `world/scenario_catalog.py` defines the immutable `ScenarioPreset` catalog; every existing `ScenarioName` currently resolves to a code-authored version (`"1"`). Resolve the requested scenario through `resolve_scenario` in the actual creation path.
- `world/scenario.py::create_storm_hotel_run` is the sole production `Run.objects.create()` path and encloses Run/roster/history creation in its transaction. Resolve the selected code once before persistence; if resolution returns no preset, fail before creating any row. Never create a new Run with a null or inferred manifest. Derive and persist the manifest from the resolved preset in that same transaction.
- `world/models.py::Run` already stores `scenario`, `bootstrap_ruleset`, typed Sandbox settings, schedule and other effective setup fields. Add one nullable JSON field named `scenario_manifest` for definition evidence. Do not add a model default or data migration: rows predating the field have no proof and must remain null.
- `world/services.py::serialize_run` is used by both create and detail responses. Include strict manifest readback there. Keep the list-summary projection unchanged unless source audit demonstrates it is the actual full detail contract.
- `world/views.py::run_detail` reads the persisted Run through that serializer. Readback must distinguish `null` (unversioned) from a malformed or internally inconsistent non-null manifest. Do not silently repair bad evidence from the current catalog.
- `docs/decisions/0054-curated-versioned-scenario-definitions.md` accepts explicit version pinning for new Runs and explicitly forbids inferring versions for historical Runs. ADR-0003 and simulation invariant 9 require recorded history/state to remain authoritative for replay.

## Manifest contract

Persist a strict schema-versioned object with only identity evidence justified by the current catalog:

```json
{"schema_version": 1, "scenario_code": "storm_hotel", "definition_version": "1"}
```

In this slice, “resolved selection” means only the selected preset identity: the current creation request selects a scenario code and exposes no additional typed scenario-option values. The manifest is not a complete snapshot of effective Run configuration. Schedule, roster, typed Sandbox settings, provider, seed, bootstrap ruleset and generated state/history remain authoritative in their existing Run fields and related rows. Do not duplicate them in the manifest. Before any later slice exposes typed scenario options, it must extend and review the manifest schema with a typed `resolved_options` object that records exactly the selected values declared by the chosen preset; defaults and supported ranges remain defined by the catalog. It must not silently treat the preset identity alone as a complete selection.

Use a frozen, strict typed model (extra keys forbidden; code must be a supported stable scenario code; version must be a non-empty strict string; schema version must be the supported strict integer). Persist its canonical JSON-compatible dump. Do not constrain readback to the current catalog's latest version: a future catalog may advance while old pinned Runs remain readable. On serialization validate the stored shape and require `scenario_code == Run.scenario`; return null unchanged for legacy rows. Invalid non-null evidence must fail visibly rather than being replaced with a current version.

The request stays code-only and creation resolves the current definition version server-side for new Runs. Add `scenario_manifest` to create/detail responses and the corresponding OpenAPI schema without changing request shape or list-summary response. Do not add a frontend setup control in this slice.

## Implementation and evidence

1. Add the typed manifest contract and nullable `Run.scenario_manifest` field; generate one forward migration with no data operation or default.
2. In the transactional creation path, resolve the selected code once and fail before persistence if no preset resolves. Retain existing validation/construction, and persist the resolved code/version manifest on the new Run. A newly created Run can never have a null/inferred manifest. Existing `scenario` and all effective configuration fields remain as before.
3. Validate persisted `scenario_manifest` values and expose the field in shared create/detail serialization. Document `scenario_manifest: null` as unversioned in OpenAPI. Preserve the list summary and frontend parsing contracts.
4. Add migration coverage from the current prior migration that creates a historical Run, migrates forward, and proves its original scenario and ruleset remain intact with `scenario_manifest=null`. Add actual create-API then database-reload/detail-API coverage proving the selected non-default supported code and its resolved version persist and read back. Include an existing default creation path and a legacy-null Run detail response that proves `scenario_manifest: null` is exposed as unversioned. Add a negative readback case for a code mismatch or malformed non-null manifest and ensure it fails for that inconsistency. Extend the existing OpenAPI contract test for the additive nullable field.
5. Demonstrate the create/readback test is sensitive to the behavior: temporarily remove manifest assignment in the creation path and run the focused test to observe failure, restore the source, and rerun. Avoid tests that merely compare the catalog constant with itself. Keep migration tests at their established transaction boundary.
6. Run focused tests, migration consistency checks, relevant replay/bootstrap tests, and the full Django suite with `--parallel 4`; run `git diff --check`. Obtain a fresh independent review of the exact final diff, fix findings and repeat review. Publish an OPEN/DRAFT PR and own hosted checks to green; do not merge.

## Acceptance and non-goals

- A newly created Run has `scenario_manifest` resolved from the selected catalog preset, visible after database reload through create/detail API contracts.
- An old row migrates with `scenario_manifest=null`; no historical version is guessed. A direct/legacy Run with no manifest also serializes as unversioned.
- Non-null malformed or mismatched evidence fails visibly; readback does not upgrade old versions to the current catalog version.
- Existing `Run.scenario`, `bootstrap_ruleset`, schedule, roster, typed Sandbox values, generated people/history and replay outcomes remain unchanged.
- No RNG or simulation behavior changes. No list-summary/frontend contract change, study/Run/provider/model action, richer controls, or ratio-profiler extension.

If the manifest cannot stay additive without changing historical or replay semantics, stop and report the concrete conflict before broadening scope.
