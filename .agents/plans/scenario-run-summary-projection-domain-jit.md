# Scenario Run-summary projection domain JIT

## Authority and exact base

This is a behavior-preserving extraction of scenario-specific Run response summaries for the active Session 4 domain API decomposition goal. Exact base is current `main@24f22bd1ce7190bb258e6068c2951d96e681beec`, after PR #362 merged. `world.runs.projections` remains responsible for Run endpoint response assembly; this slice moves only the summary rules for the `ratio_staffed_hotel` and `capacity_study` scenarios into the already-owned `world.scenarios` package. The previous staff-work offer and room-visit owner commits are independent and not part of this base; preserve their plans/commits for manager integration. Do not edit the manager-owned parent/knot map or accumulation branch.

## Source and test map

`world/runs/projections.py::serialize_run` already materializes the ordered `people` and `locations` lists before constructing the response. It then builds two scenario-gated dictionaries:

- `ratio_staffed_hotel`: role totals, guest party count, guest-bedroom count, total bedroom count and maximum bedroom floor.
- `capacity_study`: selected guest count, actual guest/staff/total counts, and staff counts grouped and sorted by `(job_code, staff_schedule_code)`.

These calculations are pure projections of the already-selected `run`, `people`, and `locations` data; they issue no query and do not change Run creation, roster validation, scenario manifest, or persisted state. They are the only reason `Counter` and `CAPACITY_STUDY_SCENARIO` are imported by `world.runs.projections` beyond these blocks. The scenario domain already owns typed scenario definitions, configuration, bootstrap construction, HTTP catalog and behavior tests, so `world/scenarios/projections.py` is the domain destination. It must not become a shared serializer registry.

Existing endpoint behavior coverage is in `world.runs.tests.test_run_api.RunApiBehaviorTests.test_ratio_scenario_creates_and_reloads_125_person_party_room_snapshot`, which checks ratio totals, party and bedroom summaries on create and detail, and `world.scenarios.tests.test_capacity_study_scenario.CapacityStudyRunApiTests.test_independent_guest_points_and_typed_roster_persist_through_create_and_detail`, which checks the capacity summary on create and detail for both guest points. Keep these tests and their owning packages unchanged.

## Bounded change

- Add a focused `scenario_run_summary(run, people, locations)` function in `world/scenarios/projections.py`. Return the same additive summary mapping for `ratio_staffed_hotel` and `capacity_study`, and `{}` for every other scenario.
- Replace the two scenario-specific blocks in `serialize_run` with a call using the lists it has already loaded. Preserve the exact top-level keys and values, role and party predicates, bedroom predicate, floor default, staff grouping, tuple sort and field order.
- Preserve `world.runs.projections.serialize_run`, its endpoint response assembly, query selection, relation loading, model/persistence contracts and all external API behavior. Add no query to the new projection.
- Keep scenario setup/catalog behavior, schema, API/OpenAPI declarations, models, migration ownership, bootstrap, random streams and study execution unchanged. Do not run a capacity-study Run.

## Validation and review

- Obtain fresh independent exact-plan review against the exact base before source edits.
- Run the two existing named Run and capacity-study API behavior tests. No new test is required for a behavior-preserving move unless exact source review identifies an uncovered outcome; do not add a module-placement test.
- Run `manage.py check`, compileall on changed Python modules, Ruff on changed files and `git diff --check`.
- Obtain fresh independent exact-diff review of the final owner commit. Fix findings, repeat affected validation and review the corrected diff.
- Hand off the exact owner JIT/source commits and evidence for serial admission to the manager-owned rolling accumulation. Do not publish a per-batch PR or edit the manager branch.

## Stop boundary

Stop if current source or tests show that either summary depends on behavior outside the already-materialized inputs, if scenario-specific output must be versioned or changed, or if moving it would change a response field or database access. Report the exact contract and keep Run response assembly and scenario product behavior unchanged.
