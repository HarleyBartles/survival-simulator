# Stage 7 `world/scenario.py` staff-roster extraction JIT

## Status and authority

This is a narrow implementation JIT routed from the [repository source and test decomposition plan](repository-source-decomposition-plan.md). Its audit is refreshed to exact current `main@0526c092b916fb2f0db2e3ee125437d247b7ff3d` (2026-12-18). Since the previous audit base `6e6f02104d0f715037794ecd3c55c2872f06cd38`, PR #327 changed three Stage 6 planning files only; the current `world/scenario.py`, scenario importers/tests, parent decomposition plan, product roadmap, feature map and relevant ADRs are unchanged. Refresh the source, parent plan, imports, tests and ADRs against exact current `main` and obtain a fresh exact-plan review before implementation. This planning artifact authorizes no source edits, test edits, dependency changes, database/API use, simulation Run, provider/model call, runtime process or resource use. A separately assigned implementation goal is required.

The parent plan and this child JIT are retained under [Completed Artifact Custody](../contracts/standards-certification.md#completed-artifact-custody). Do not retire the parent or the merged PR #325 knowledge-projection compatibility artifact as part of this slice.

## Decision and boundary

Extract one cohesive, pure staff-roster configuration and validation module at `world/scenario_rosters.py`. The module will own `StaffRosterMember`, the built-in `STAFF_ROSTER`, `STAFF_COUNT` and `MINIMUM_PERSON_COUNT`, the management-coverage scenario identifiers and population constant, the two management-coverage roster variants, `MANAGEMENT_COVERAGE_SCENARIOS`, `staff_roster_for_scenario`, and `validate_staff_roster`.

`world.scenario` remains the scenario/run-construction compatibility façade. It will import and re-export the moved public names so existing direct imports continue to work. Do not change callers, scenario identifiers, selector behavior, default roster identity/content, management-coverage variants, validation errors, or validation return values. Keep `validate_scenario_population` in `scenario.py`; its overall bound combines the built-in roster size with `MAX_SUPPORTED_PERSON_COUNT` and applies the fixed-112 management-coverage population contract at the run-construction boundary.

This is a structural ownership move, not a new scenario registry or scenario-authoring system. Keep scenario selection, run request/configuration behavior, all generated seed streams and draw counts, roster/person creation order, bootstrap state, event schedule and causal ordering, persistence, and transaction/runtime ownership unchanged.

The relevant contracts are [ADR-0013](../../docs/decisions/0013-use-exclusively-owned-run-state.md) for exclusive Run-state ownership, [ADR-0018](../../docs/decisions/0018-typed-codex-catalog.md) for typed catalog identifiers, [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md) for keeping scenario-backed eligibility and ordered decisions unchanged, and [the simulation invariants](../../docs/v2/simulation-invariants.md), especially seeded variation, replay inputs and causal ordering. The [feature map](../roadmaps/version-two/feature-map.md) and [v2 roadmap](../roadmaps/version-two/roadmap.md) contain no product disposition this structural move changes; leave them unchanged unless implementation reveals a durable decision change.

## Source and dependency map

- At current main, `world/scenario.py` is 944 lines with 10 top-level class/function declarations and 21 imports. It has four distinct regions: deterministic scenario roster data and validation; population bounds and ratio-roster conversion; supervisor-first order plus bootstrap event materialization/topological order; and `create_storm_hotel_run`, a single `@transaction.atomic` constructor that builds the Run and its bootstrap state.
- The proposed roster module depends only on typed job/schedule definitions in `world.codex` and service-coverage windows / scenario identifiers in `world.scenario_contract`. It must not import `world.scenario`, `world.roster_validation`, ORM models, `world.bootstrap`, or runtime services.
- `world.roster_validation.py` locally imports `MAX_SUPPORTED_PERSON_COUNT` from `world.scenario` while deriving ratio-roster viability. Keep `_ratio_roster_members` in `scenario.py`; do not make the new roster module depend on `roster_validation`, since that would create a back-edge through the local import.
- Keep `MAX_SUPPORTED_PERSON_COUNT`, `SCENARIO_NAMES`, non-management scenario identifiers, `validate_scenario_population`, `_ratio_roster_members`, `_RATIO_STAFF_POSTS`, `_supervisor_first_roster`, `_scenario_rng`, `_event`, `_ordered_event_specs`, and `create_storm_hotel_run` in `scenario.py`. These either own the existing scenario/population interface, adapt a request-level roster, define deterministic creation order, generate namespace-isolated random streams, materialize/order causal bootstrap events, or own the database transaction and initial state.
- Current production callers import scenario names and `create_storm_hotel_run` through `world.scenario` from `world.views` and `world.services`; `profile_longitudinal_run` imports the scenario population constants and roster selector. `world.roster_validation` retains its local max-population import. Preserve those paths. Existing tests also import the compatibility path, including `world.test_staff_identity`, `world.test_manager_coverage_scenarios`, `world.test_profile_longitudinal_run`, and constructor-focused test files.
- `world.test_room_inventory` imports `world.scenario` as a module and patches constructor globals such as `Faker`, room-inventory builders and `_scenario_rng`. Keep the constructor and those globals in `world.scenario`; do not redirect or rename the patch points.

## Existing behavior evidence and validation plan

Existing tests already exercise the behavior this move must preserve; do not add a test that only checks the new module or import shape.

- `world.test_staff_identity.StaffIdentityTests` covers the built-in roster's job/schedule coverage, named roster contents and reporting links, job/schedule incompatibility, cyclic reporting and self-reporting, alongside run-created staff outcomes. Keep the behavior assertions and their existing compatibility imports.
- `world.test_manager_coverage_scenarios.ManagementCoverageScenarioCreationTests` covers ordinary versus control/experimental run population, roster and schedule behavior, population rejection, scenario configuration and API run selection. These tests protect the scenario selection and run-construction boundary.
- `world.test_profile_longitudinal_run.ProfileLongitudinalRunCommandTests` consumes `staff_roster_for_scenario` to validate and compare the advertised roster to the run response and profile metadata.
- `world.test_room_inventory.RoomInventoryScenarioTests.test_seeded_room_placement_and_names_do_not_perturb_profiles` proves the namespace-isolation contract while patching constructor-owned `world.scenario` globals. Keep those patch targets in place. `world.test_bootstrap` also covers explicit-seed replay, display-name independence and same-seed bootstrap event/state replay; include these existing tests in the focused constructor validation.
- Before any implementation, run the focused existing roster and scenario behavior groups, including the named classes above and the relevant profile-command selection/verification tests. Run the full Django suite using the repository's current required invocation. Do not move behavior tests merely to mirror files.
- Use `git diff --check` and the applicable Django checks. Do not run API services or live simulation/provider work for this extraction.

## Acceptance criteria

1. `world.scenario_rosters` owns exactly the immutable built-in/management-coverage roster definitions and pure roster validator listed in the boundary section, with a one-way dependency on `world.codex` and `world.scenario_contract`.
2. `world.scenario` re-exports the existing names and keeps the same class/function objects and default roster behavior available to current callers.
3. `world.views`, `world.services`, `world.roster_validation`, the profiler command, and existing tests need no import-path or patch-target changes.
4. No code in `validate_scenario_population`, ratio adaptation, supervisor-first order, random stream derivation, bootstrap construction, event materialization/order, or the transaction-owning constructor changes beyond importing the moved names.
5. Existing roster, scenario-selection, run-construction, seed/replay and event-order behavior tests pass; all supported scenarios retain their current identifiers and population constraints.
6. The focused existing behavior groups and full Django suite pass; independent exact-head review verifies dependency direction, compatibility exports, and absence of semantic changes.
7. No ADR, feature-map disposition or product roadmap change is required. Update those canonical artifacts only if the implementation review demonstrates that a durable product/architecture decision changed.

## Stop conditions

Stop and return for design review if the extraction requires changing the scenario catalog/selection contract, scenario-specific population rules, typed roster semantics, validation policy, bootstrap seed/order, initial event chronology/state, ORM transaction ownership, `world.scenario` compatibility exports, or existing constructor patch points. Do not expand this slice into scenario factories, generic registries, constructor decomposition, seed redesign, event scheduling, schema/API work, or simulation measurement.
