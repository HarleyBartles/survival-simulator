# People-owned staff roster validation JIT

## Authority and exact base

This is the next behavior-preserving People domain extraction in Session 4's active decomposition workstream. The exact owner source base is `33f9f1304ae8c0a6d091183c319313b542fe46e1`, which is based on current main `9ca062fbc5092b74cb126509557bb93deccf4618` and includes the reviewed staff-profile projection batch. Refresh this JIT's callsite and test map if current main or the owner branch changes before implementation.

## Source map and boundary

`world/roster_validation.py` is a 355-line pure, deterministic staff-roster domain module. It defines `StaffRosterEntry`, `StaffRosterValidationRequest`, the structural/coverage result models, structural and shift-coverage analysis, `analyze_staff_roster`, and `_staff_roster_analysis_payload`. The cohesive target is `world/people/roster_validation.py`; move the module body unchanged so request validation, roster rules, coverage calculations and payload projection have one People owner.

Current direct consumers are:

- `world/people/views.py`, which owns the existing `people-roster:validate` HTTP handler and calls request parsing, roster analysis, and response projection.
- `world/runs/views.py`, which uses the same typed request and analysis when creating ratio-staffed Runs and places the analysis in the existing Run creation response.
- `world/scenario.py` and `world/capacity_study.py`, which validate the typed roster for scenario construction and the capacity-study comparison input.
- `world/management/commands/profile_longitudinal_run.py`, which parses the same roster request for the profiler.
- `world/people/tests/support.py`, `world/people/tests/test_roster_validation.py`, `world/scenarios/tests/test_capacity_study_scenario.py`, and `world/test_services.py`, which build and verify the current roster contract.

Update these internal imports to `world.people.roster_validation`. Leave the HTTP handler and route definitions in their current People and Runs packages, and preserve named routes, `reverse()` callers, validation ordering, create-response fields and all failure statuses. Keep `world/roster_validation.py` as a thin compatibility facade that re-exports the existing model/function names (including `_staff_roster_analysis_payload` and the current private helpers); it must contain no duplicate rule implementation. No known tests patch `world.roster_validation`; confirm that by scanning tracked Python sources/tests before editing.

## Scope and invariants

- Relocate only the pure roster request, structural validation, shift/family/cook coverage analysis and analysis-payload implementation into `world/people/roster_validation.py`.
- Move every internal import to the People-owned module while retaining the old root module as a compatibility facade. Do not leave internal callers routed through the facade.
- Preserve typed inputs and errors, deterministic ordering, job/supervisor compatibility, guest-code collision checks, effective Run schedule behavior, coverage gaps, staff-room validation, capacity-study roster validation and profiler parsing.
- Preserve the existing `/api/staff-roster/validate/` route and `people-roster:validate` name, Run creation request/response behavior, and the distinction between roster preflight and Run construction. Do not move or alter `world.people.views`, `world.runs.views`, scenario construction, Run transaction ownership, models or migrations.

## Existing behavior coverage and validation

- Keep `world/people/tests/test_roster_validation.py::StaffRosterCoverageTests` (17 existing tests) in its package and update its implementation import.
- Keep `world/runs/tests/test_run_api.py::RunApiBehaviorTests` in place. Run its existing ratio-staffed creation, preflight parity, invalid-roster/staff-room and no-persistence cases; do not relocate unrelated Run API tests.
- Run `world/scenarios/tests/test_capacity_study_scenario.py::CapacityStudyRosterValidationTests` and the focused existing `world.test_services.KnownWaterSourceCompositionTests.test_ratio_run_water_source_comes_from_that_runs_persisted_topology` case to verify the cross-domain and service test consumers.
- Run `manage.py check`, compileall, Ruff for the moved module and changed callers, `git diff --check`, a scan for stale internal imports and patch targets, and a compatibility-import check against the same underlying objects.
- Add no test that only pins the new file path or import shape; retain the behavior tests that prove validation and route behavior.

## Stop conditions and custody

Stop if moving the module requires changing roster policy, effective-schedule semantics, route/response behavior, Run construction, profiler inputs, capacity-study behavior, persistence or schema. Keep this JIT tracked through integration into the manager-owned rolling PR; do not create a separate per-batch PR. The repository decomposition parent and work-slice register remain manager-owned.
