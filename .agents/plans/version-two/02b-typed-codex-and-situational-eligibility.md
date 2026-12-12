# Plan 02b: Typed codex and situation-grounded eligibility

> **For agentic workers:** Use the `executing-plans` skill and implement this plan inline. This plan is committed before implementation. Refresh it if merged code changes the listed interfaces.

**Goal:** Make the codex the validated source of scalar, activity, setting, trait and condition meanings, and prove that the engine offers activities only when a person's current pressure and the hotel's actual offerings justify them.

**Current evidence:** PR #45 is merged at v2 commit `6ff7ecc`. `world/codex.py` centralizes enums and dictionary definitions, but the dictionaries have no runtime schema. `PersonState.needs` validates declared pressure names and normalized values; `traits` validates values but not names. `build_options` uses the person's pressure threshold, location activity list, role and party access, but silently ignores unknown activity and setting values. Its callers pre-filter reachable locations. The current shelter negative test has no shelter offering, so it cannot prove the danger threshold suppresses shelter.

**Architecture:** Reuse Pydantic, already the application's packet validator. Define strict models for shared catalog entries, with bounded scalars, explicit low/high meanings, units and positive activity durations; serialize the same validated models into the person packet and codex endpoint as JSON-mode data. Keep eligibility deterministic in the existing `build_options` function: a location offering, declared activity and setting, sufficient corresponding pressure, role and party permission, and caller-established reachability are all required. Unknown catalog entries are configuration errors, not silently dropped choices. Do not add a generic rule engine or new package.

The bounded catalog decision is recorded in [ADR-0018](../../docs/decisions/0018-typed-codex-catalog.md), amending [ADR-0017](../../docs/decisions/0017-structured-jev-state-and-grounded-option-criteria.md).

**Decision contract:** Add explicit endpoint meanings for each need and trait, clarify that normalized trait and pressure values are model intensities rather than probabilities, describe signed activity effects, and preserve location setting values' normalized semantics. Because the provider packet's catalog meaning changes, bump the numeric packet contract version once in `world/codex.py`; keep contract identity unversioned and clear disposable local runs rather than adding back-compat logic.

**Acceptance:**

- The codex rejects out-of-range thresholds/effects, non-positive activity durations, unknown trait names, and invalid activity or setting identifiers.
- At and above a need's defined offer threshold, an activity is offered only if the location declares it and the actor can access it; below the threshold or without the offer it is absent.
- `rest` and `shelter` have both meaningful positive and negative tests. In particular, a supported shelter offer is suppressed below perceived-danger threshold and appears when that person's own perceived-danger value reaches the threshold.
- `hide` and `safety` are not catalogued activity identifiers. Supplying either as a location activity raises a clear configuration error rather than silently becoming an option or disappearing without explanation.
- Option order, labels and reasons are stable for identical input. Reasons state the measured pressure and threshold that enabled the choice and the offered setting; no internal destination ID is inserted into Jev's criterion prose.
- Every catalog definition sent to Jev has the same validated values as the catalog endpoint. Engine mechanics, timing, replay inputs, and SimPy scheduling do not change.
- There is no new dependency.

**Research:** Pydantic models provide field validation and nested serialization; constrained fields express bounds, and the same models can generate JSON Schema. Reuse the installed Pydantic boundary rather than adding a second schema or rules package. References: [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/), [field constraints](https://docs.pydantic.dev/latest/concepts/fields/#field-constraints), [JSON Schema](https://docs.pydantic.dev/latest/concepts/json_schema/).

## Task 1: Tests that expose catalog and eligibility gaps

**Files:** Modify `world/test_rules.py`, `world/test_decision.py`, and `world/test_api.py`.

- [x] Add tests showing unknown trait names are rejected while declared normalized traits remain valid.
- [x] Replace the current vacuous shelter assertion with a location that actually offers shelter. Prove low danger suppresses it and pressure at the documented threshold offers it. Prove rest similarly crosses its own threshold.
- [x] Add boundary cases just below, exactly at and above at least one threshold; document and assert the inclusive threshold behavior.
- [x] Add negative tests showing `hide`, `safety`, an unknown activity and an unknown setting cannot silently disappear into a seemingly valid simulation.
- [x] Capture the packet/API catalog payload and prove it has explicit per-scale endpoint meanings and units. Replace the stale-revision assertion with rejection of packet contract revision 3 after the bump to 4.
- [x] Run focused tests before implementation and observe the relevant failures. Temporarily break the threshold path or catalog validation to prove the positive/negative tests fail for the intended reason; restore behavior before proceeding.

## Task 2: Model the canonical catalog with Pydantic

**Files:** Modify `world/codex.py`.

- [x] Add a `TraitName` enum and strict Pydantic models for pressure, activity, setting, trait and condition definitions. Use the existing `NormalizedScalar` for bounded values, a separate bounded signed delta for activity effects, and strict positive integer durations.
- [x] Give each pressure and trait explicit zero/one endpoint descriptions. Keep thresholds and rates in one definition, with rates named to show their time unit. Define activity effects as signed changes applied on completion. Define setting privacy and social-opportunity endpoints without implying probability.
- [x] Instantiate the catalogs through the models with `extra="forbid"`; validate all profile traits against `TraitName` and normalized range.
- [x] Provide a small canonical serialization function using `model_dump(mode="json")` for catalog maps; avoid duplicate mapping/field names and keep enum serialization stable.
- [x] Update the packet numeric version to 4 exactly once. Keep the contract ID unversioned and add the new scalar/effect semantics to the canonical terms sent with each packet.

## Task 3: Use typed catalog definitions and deterministic eligibility

**Files:** Modify `world/rules.py`, `world/decision.py`, `world/engine.py`, `world/bootstrap.py`, and `world/views.py`.

- [x] Replace dictionary indexing with typed model access in option building, pressure ranking, bootstrap rates/effects and SimPy mechanics.
- [x] Make `build_options` reject unknown location activity and setting identifiers with a useful, stable error. Preserve role/party checks and the existing reachable-location boundary; do not add pathfinding here.
- [x] Build option reasons from the actual person's pressure, the catalog threshold and the location's declared offering/setting. Preserve stable sorting and opaque stable option IDs.
- [x] Serialize the typed catalogs at the packet and `/api/codex` boundaries from the same model instances. Keep internal target IDs out of Jev criteria.
- [x] Do not add generic `wait`, `hide`, `safety` or other activities. Do not change bootstrap choice weighting, SimPy time scheduling, activity effects, provider retries, or run persistence beyond the required packet schema bump.

## Task 4: Close documentation and validate

**Files:** Modify `docs/v2/feature-map.md`, `docs/v2/roadmap.md`, `docs/v2/codex-and-personal-knowledge-design.md`, `docs/decisions/README.md`, add ADR-0018, and update this plan.

- [x] Mark Plan 02a and Stage 2a complete at PR #45 merge commit `6ff7ecc`. Keep PR #45 evidence distinct from real-provider, replay and recovery claims.
- [x] Record the typed initial catalog decision in ADR-0018 and link it to ADR-0017; keep future codex scope explicitly open.
- [x] Update the feature map to state that catalog definitions are now typed and note any uncovered eligibility or behavioral evidence.
- [x] Run the focused rule/decision/API tests, then `manage.py test world --keepdb`, frontend lint and production build. Preserve only observed warnings. The full backend suite passed (39 tests); frontend lint passed with one pre-existing `react(set-state-in-effect)` warning in `src/App.jsx:242`; production build passed.
- [x] Run `git diff --check`; confirm no database, generated output, cache or environment files are included.
- [x] Commit the plan before implementation, then implementation and documentation. Publish PR #46 into `codex/version-2-simpy`, obtain a fresh independent Luna review of exact head `9facc9b` (green, no findings), merge at `f4c5c76`, and fast-forward the v2 checkout. No configured GitHub status checks were reported.
