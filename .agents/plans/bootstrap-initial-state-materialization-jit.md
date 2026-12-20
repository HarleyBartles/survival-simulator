# Bootstrap pre-SimPy initial-state materialization JIT

## Status and authority

This is a behavior-preserving structural slice of the setup bootstrap for rolling manager PR #357. The latest shared PR head is `f264478468381c669d686a7a237c0d1cc3ad7966`; owner HEAD `b381240e` merges that exact head into `codex/repo-scenario-roster-resolution` while preserving the five reviewed source candidate commits. The initial-state source was first implemented on shared integration head `56ce88bffe8e160740f73b5b9cd3bc735769762a`; the prior-base review and 6/6 focused plus 994/994 full serial results are historical. On the refreshed candidate, the full serial suite passed 994/994, and the bootstrap module passed 34/34 including the initial-state compatibility and history contracts. It follows completed hotel-layout and initial-world-facts work in merged PR #356. The [repository decomposition plan](repository-source-decomposition-plan.md) routes this as a named pre-SimPy phase, not as a move of the SimPy process graph.

This JIT authorizes only the pure initial-state materialization described below. It does not authorize scenario-selection or population-policy changes, bootstrap behavior changes, a new Run, provider/model work, schema/API changes, or changes to engine/runtime ownership. Keep this candidate JIT and the parent decomposition plan under [Completed Artifact Custody](../contracts/standards-certification.md#completed-artifact-custody) through manager PR #357 integration. Completed PR #356 child plans whose full outcomes are now on main have been retired in the successor batch.

## Source boundary

`world.bootstrap.simulate_bootstrap_day` currently performs these steps before creating its SimPy environment:

1. Copy input profiles in input order and create one per-person RNG using `_person_rng(seed, code)`.
2. For each copied profile in that same order, draw guest stay length/day-outing availability or set staff bootstrap mode/location; initialize conditions, intention, needs, prior-history references and traits.
3. Append that person's compact prior stay/routine events through `_initial_history` while consuming the same RNG object.
4. After every profile's historical events, append the initial guest-check-in or staff-shift-scheduled event and store its key in `outside_cause`.
5. Initialize `last_updated` at `BOOTSTRAP_START`; then construct the SimPy environment and the later process graph.

Move steps 1-4 and their event vocabulary to two one-way leaves:

- `world.scenarios.bootstrap_contract` owns the existing `BootstrapOpportunityName`, `BootstrapMealWindowName`, `BootstrapMealEventName`, `BootstrapChoiceBasisName` enums and the `EVENT` mapping. `world.bootstrap` imports and re-exports these exact objects.
- `world.scenarios.bootstrap_initial_state` owns `_person_rng`, `_initial_history`, a typed mutable `BootstrapInitialState` result, and `initialize_bootstrap_state(profiles, seed, *, initial_history_builder)`. It imports only the bootstrap contract, codex schedule/pressure definitions, scenario time constants, pressure integration, and standard-library utilities. It must not import `world.bootstrap`, scenario/ORM code, service/runtime code, or SimPy.

The result carries the already-copied `people` mapping, the per-person RNG objects, ordered initial event specs, `last_updated`, and `outside_cause`. The builder keeps the existing per-profile RNG draw order and event insertion order. The `initial_history_builder` collaborator is passed by `simulate_bootstrap_day` from its `world.bootstrap._initial_history` lookup so existing tests and callers patching that compatibility name still intercept the same call.

`world.bootstrap.simulate_bootstrap_day` remains the sole owner of input setting validation, graph and resource construction, the SimPy environment, storm event, activity/guest/staff processes, scheduling and ordering after startup, final result shape, and all subsequent event specs. Its compatibility names `_person_rng`, `_initial_history`, `EVENT`, and the bootstrap enums remain available with the same objects and call signatures. The compatibility lookup for `_initial_history` is passed into the new initialization builder at call time.

## Compatibility and behavior contract

Preserve all of the following exactly:

- Profile insertion order, profile deep-copy behavior, one isolated random stream per profile code, and every RNG draw and its order.
- Guest stay/day-outing, day/overnight staff initial location, conditions, intention and initial pressure semantics.
- Historical event keys, types, times, actor/location fields, payloads, and append order. Keep a stay-start event before that guest's prior routines, all profiles' prior-history events before the initial check-in/shift-scheduled events, and the existing per-profile order for those scheduled events.
- Initial check-in/shift event keys and `outside_cause` references; `last_updated` starts at the same logical time for every person.
- Existing bootstrap enum identities, event string values, public import names and monkeypatch target `world.bootstrap._initial_history`.
- The boundary between pre-SimPy initialization and the environment/process graph. Do not move or reorder SimPy construction, process creation, timeout/event scheduling, operational phase order, or `simulate_bootstrap_day` result assembly.

This remains setup-history generation, not a new scenario definition, study arm, bootstrap ruleset, behavior policy, or replay mechanism. Do not change `world.scenario` or persisted event/Person payload contracts.

## Behavior tests and failure-first proof

Use existing behavior coverage rather than testing module names or imports:

- `world.test_bootstrap.HotelBootstrapKnowledgeTests.test_overnight_hydration_does_not_cross_the_six_am_handoff` patches `world.bootstrap._initial_history`, then proves the altered initial thirst crosses into the expected two hydration intervals and completions before handoff. This is the compatibility/late-bound collaborator proof.
- `test_carried_in_overnight_staff_do_not_receive_sleep_recovery_while_on_shift` and `test_overnight_prior_shift_water_history_is_at_the_assigned_post` cover overnight versus day initial history and its location semantics.
- `test_seed_reproduces_bootstrap_while_a_different_seed_changes_it`, `test_display_name_changes_do_not_perturb_bootstrap_choices_or_history`, and `test_same_seed_replays_bootstrap_events_and_state` protect seed isolation and end-to-end persisted state/history.
- Do not add an event-list-order assertion: `simulate_bootstrap_day` sorts returned events by logical time and key, so append order is not an observable returned-list contract. Existing behavior assertions cover the moved state/history and its downstream effects. Prove the overnight-history test is sensitive by temporarily making prior water use the day/guest location instead of the overnight assigned post; confirm `test_overnight_prior_shift_water_history_is_at_the_assigned_post` fails, then restore before the extraction. Keep the patch-target test as the integration proof that late-bound `world.bootstrap._initial_history` still flows through the new initialization phase.

Do not snapshot an entire generated population or persist a test-time baseline receipt. Keep tests on the meaningful history, causal and seed behavior instead of module/import shape.

## Validation and acceptance

1. The new modules have one-way dependencies into codex/scenario-time contracts and standard-library/pressure functions. `world.bootstrap` is a compatibility facade for the moved names.
2. `simulate_bootstrap_day` delegates only its pre-SimPy startup phase; environment creation and every later process/event remain at their current call site and in current order.
3. The existing overnight prior-water behavior assertion fails under the described location mutation and passes after restoration.
4. The focused bootstrap group passes, including the exact patch-target, prior-history, overnight/day, seed-isolation and replay tests above.
5. The full serial Django suite passes on the exact candidate; no API server, live Run or provider/model call is used.
6. `git diff --check` and Ruff for changed Python files pass. A fresh independent exact-diff review checks RNG consumption, event/payload order, compatibility aliases, dependency direction and unchanged SimPy ownership.

## Stop conditions

Stop and keep the implementation out of scope if preserving the event/RNG contracts requires changing seed derivation, historical activity semantics, initial state, event vocabulary values, causal interpretation, SimPy process order, persisted records, bootstrap ruleset identity, or the compatibility patch point. Do not widen the slice into staff/cook operation extraction, scenario resolver or roster policy, bootstrap engine phases after environment creation, or Run transaction/lifecycle changes. If a test exposes an existing behavior gap, report the exact contract and test evidence before changing behavior.
