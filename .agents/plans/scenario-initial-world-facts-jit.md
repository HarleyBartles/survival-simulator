# Scenario initial-world-facts specification extraction JIT

## Status and exact base

Status: source candidate is refreshed to exact shared base `ec4d7e1eeeaf1035f41102be000ae586bee99cc6`; final exact-plan review on this refreshed parent/JIT is pending, then the focused current-base validation must be rerun.

Exact shared integration/source base: `ec4d7e1eeeaf1035f41102be000ae586bee99cc6`. The candidate was first reviewed and implemented on `26362fb54a097bfeba8a92b25b23eddf7464ebf9`, then refreshed and reviewed on `d8d692323e3fe86a73b4ddc5f3be873e372210c2`. The intervening Session 4 person-state-at projection is integrated at `421ead8b`. Since 421, Session 3 integrated advance-event materialization in `world/runtime/advance_events.py` at `73778cff`, and Session 4 integrated the run-list summary projection in `world/api/projections/runs.py` at `ec4d7e1e`; the changes are in `world/services.py`, `world/runtime/advance_events.py`, `world/views.py`, `world/api/projections/runs.py`, and related plans/tests. They do not touch `world/scenario.py`, `world/bootstrap.py`, `world/engine.py`, or the selected behavior tests. The parent decomposition plan is refreshed to ec4d; obtain fresh exact-plan review before final focused validation and handoff. The previous Session 1 profile/bootstrap-input and engine-arrival-exposure batch is integrated in PR #356 at `b3b6efc`; its child JIT remains in custody through that PR.

This is a structural move only. It does not change scenario selection or versioning, person/profile generation, seeded streams, guest/staff bootstrap execution, event keys or order, evidence semantics, staff-work eligibility, persisted state, API behavior, schemas, Run execution, or provider/model work.

## Source map and selected boundary

`world.scenario.create_storm_hotel_run` is the only production caller that composes the initial facts after bootstrap and Person creation. Its current in-memory specification block is the ordered assembly of:

- Bootstrap event specs and per-person experienced Evidence, including capacity-study lane-key remapping.
- Party check-in events and owner-scoped party-roster/meal-schedule Evidence.
- Staff-accommodation-policy event and staff-owned policy Evidence.
- Initial scheduled StaffTask specs and their availability event specs, if a catalog definition uses scheduled creation. At this exact source base every `STAFF_WORK_DEFINITIONS` entry is demand-driven, so this loop currently emits no initial task or task-availability event; preserve this existing behavior and code path exactly.
- The road-closure report and manager-to-staff briefing/Evidence with the existing causal key and arrival-derived time.
- The simulation-start event and per-person initialized-history event specs.

The candidate moves this complete specification assembly (currently `world/scenario.py`, approximately lines 440-617) into one named function, `world.scenarios.initial_world_facts.build_initial_world_fact_specs`. Its output remains the existing ordered tuple of mutable dictionaries: event specs, evidence specs, and task specs. This is one responsibility boundary: assemble the initial persisted event/evidence/task facts from already-resolved scenario and bootstrap state. It is not a new event policy, schema, generic builder framework, ORM adapter, or persistence layer.

Inputs are explicit: the bootstrap event sequence and optional capacity-study lane-key maps; the already-created `people_by_code` and `locations` mappings; the already-resolved schedule; the Run's bootstrap-ruleset string; the ratio-scenario flag; and the existing start/storm logical times. Use the same model instances, dictionaries, sequences and schedule object. The helper may read their already-materialized scalar fields and cached supervisor relation only. It must not access a Django manager/queryset, issue a database query, write a model, open a transaction, generate random/Faker values, mutate input objects, or import `world.scenario`.

The new module may import the existing vocabulary and the pure bootstrap-reference remapper. Keep `_ordered_event_specs` and `_event` at their current `world.scenario` lookup/call sites. In particular, `world.test_capacity_study_scenario` patches `world.scenario._ordered_event_specs` and `world.scenario.simulate_bootstrap_day`; preserve both names and their invocation sites. Existing tests also read `world.scenario.STORM_START_EVENT_KEY` and `world.scenario._remap_bootstrap_event_references`; retain these as explicit compatibility imports even though the new leaf owns their internal use. No production caller, API, view, service, or test patch target moves. No compatibility export is required for the new builder.

`world.scenario` remains the owner of scenario and roster resolution, random/Faker construction, hotel layout and Location/Connection persistence, bootstrap call/lane execution, Person persistence, Run transaction, history coverage, event ordering and `_event` projection, and the ordered `WorldEvent` / `StaffTask` / `Evidence` bulk writes. Preserve the exact spec-list append order and every dictionary key/value. Preserve validation failures for an unmapped capacity-study event reference, event-key uniqueness/causality checks in `_ordered_event_specs`, and persistence ordering. The new `world.scenarios` leaf must not import the constructor or introduce an import cycle.

The scoped exact source/test audit confirms `world.scenario.py` is 654 lines at this base. Its imports for `defaultdict`, the event/evidence vocabulary and the StaffWork catalog are used by this block; retain or remove only imports whose actual post-move use is verified. `build_scenario_bootstrap_inputs`, `world.scenario_bootstrap_events`, and `world.hotel_layout_specs` already occupy adjacent one-way responsibilities. Do not relocate or combine any of those modules as part of this JIT.

## Behavior evidence and validation

Use existing behavior coverage rather than a shape or receipt test. Before the move, run these exact-base groups and record the outcomes outside the repository:

- `world.test_bootstrap.HotelBootstrapKnowledgeTests.test_same_seed_replays_bootstrap_events_and_state`
- `world.test_bootstrap.HotelBootstrapKnowledgeTests.test_manager_receives_road_report_then_staff_learn_it_from_him`
- `world.test_bootstrap.HotelBootstrapKnowledgeTests.test_no_kitchen_task_is_scheduled_before_live_meal_demand_exists`
- `world.test_api.HotelRunApiTests.test_new_run_persists_one_personal_live_start_baseline_with_coverage_cursor`
- `world.test_party_meal_plans.PartyMealInvitationTests.test_checkin_records_owner_scoped_party_roster_and_meal_schedule_facts`
- The current capacity-study matched-seed creation test that checks bootstrap event-key maps, linked persisted history, and treatment staff history.

For a fixed seed, capture from the public constructor the ordered persisted event signature (sequence, logical time, kind, actors, person/location codes, causal sequence and payload), evidence signature (event sequence, owner code, subject, predicate, value, kind, source and learned/effective times), task signature (code, template, status, target, availability/expiry and causal sequence), and Run history-coverage cursor/ruleset. Repeat the same capture after extraction and require byte-identical canonical output. Include both ordinary mixed-population and capacity-study guest/staff-lane construction so lane-key remapping and the ordinary path remain covered. Keep capture harness and signatures outside the repository and remove them after comparison.

If a candidate contract is not exercised by existing behavior tests and the persisted-signature comparison is insufficient to establish it, add a behavior-level test only for that concrete gap. First show the test fails when that observable contract is deliberately broken, then restore the implementation. Do not add an import-shape test, duplicate deterministic snapshot, or development receipt.

After the move, rerun the listed behavior groups and the exact persisted-output comparison. Run `git diff --check` and the repository validation hook applicable to backend source. Do not expand this change to fix unrelated failures.

## Acceptance, ownership, and stop conditions

Acceptance requires:

1. The public `create_storm_hotel_run` API, transaction and ORM read/write locations/order are unchanged.
2. Fixed-seed persisted event, evidence, task, history-coverage and ruleset signatures are byte-identical across ordinary and capacity-study paths.
3. The exact current scenario patch points for `_ordered_event_specs` and `simulate_bootstrap_day` still resolve in `world.scenario` and retain call order; the tested `STORM_START_EVENT_KEY` and `_remap_bootstrap_event_references` compatibility bindings also remain.
4. The new leaf makes no ORM query/write, consumes no RNG/Faker state, has no import cycle, and does not import `world.scenario`.
5. `world.scenario_bootstrap_events` retains remapping, event ordering and `_event` projection; `world.scenario` retains all transaction, event-ordering and persistence ownership.
6. Fresh read-only exact-diff review passes on the final owner commit before handoff. Send exact shared base, owner commits, review and validation evidence to the manager; do not modify the shared integration branch.

Stop and retain/defer this move if it requires changing generated keys/payloads, causal timing, persisted evidence ownership/visibility, staff task semantics, event order, RNG/Faker state, transaction scope, database query behavior, or any product/API/model contract. Preserve the parent decomposition plan and this JIT through PR #356; retire the prior batch JIT only after that PR is merged to main and its promoted outcomes are present on the refreshed main base. This goal does not authorize a new Run, API server, provider/model request, schema, or resource work.
