# Bootstrap choice projection and selection JIT

## Status and exact source

This child plan is refreshed for rolling Session 1 decomposition handoff to manager PR #357. The latest shared PR head is `1e33c0142880cd5b0e0e3e55258110c640e19110`; owner baseline `8ce50294c786e01eaacb6d0781950f66d2d35039` merges that exact head into `codex/repo-scenario-roster-resolution` after the owner source candidate. The intervening shared changes add housekeeping/restaurant operations and update `world/services.py`, `world/runtime/advance_events.py`, and `world/test_services.py`; they do not touch `world/bootstrap.py` or `world/scenarios/bootstrap_choices.py`. Prior source/test evidence at f264 is historical until validation is rerun on this combined head.

Fresh-context exact-plan and final-diff reviews passed on the candidate based on PR #357 head `1e33c0142880cd5b0e0e3e55258110c640e19110`. The owner merge is `8ce50294c786e01eaacb6d0781950f66d2d35039`, containing source batch commit `5cf24899`. Current-base validation passed: the five focused tests (5/5), `world.test_bootstrap` (34/34), full serial Django (996/996), Ruff, compileall and diff check. The failure-first selector mutation proof passed before extraction and the existing selector test passes through the extracted helper. This plan does not authorize product behavior, schema/API changes, Run/provider/model work, or changes to the seeded SimPy pipeline.

## Boundary and source map

`world.bootstrap.simulate_bootstrap_day` remains the sole owner of its environment, profile state, per-person RNG streams, SimPy processes, resource requests, event creation, causal keys, result ordering and result assembly. The next candidate is the nested bootstrap choice preparation used by the guest and staff processes:

- `activity_options(profile)` resolves the currently reachable location records, constructs a `PersonState` and (for staff) a `StaffProfile`, then delegates candidate eligibility to `world.rules.build_options` with the current simulation time, reachable-location set, and `include_pressure_deferral=False`.
- `choose_option(profile, options, extra=None)` applies the current need-pressure and social-opportunity weights, consumes one `rng.uniform(0.8, 1.2)` draw per regular option, appends any preweighted extra candidates, then consumes one `rng.random()` draw for weighted selection. Its `extra` candidate is the seeded guest `DAY_OUTING` opportunity. It does not select the separate pre-shift meal opportunity.
- `pair_evidence(options)` serializes the eligible candidate fields written into existing bootstrap choice event payloads.

The helpers are called by local hydration, guest hotel routines, and the guest day-outing choice path. Keep reachability graph construction and `_route` calls, supervisor lookup, staff-duty resolution, day-outing candidate construction, and every event write in `world.bootstrap`. The pre-shift meal selector is a separate path and remains untouched. Move only the read-only typed option projection, weighted selection, and eligible-pair serialization into one scenario-owned leaf at `world/scenarios/bootstrap_choices.py`. Keep thin local wrappers at their current call sites so orchestration and call order stay visible. The leaf must not import `world.bootstrap`, Django models, ORM, transactions or SimPy.

Inputs to the leaf must remain explicit and read-only: current profile values, the existing people lookup used only to resolve supervisor data, already-resolved reachable locations, simulation time, option list, optional extra candidates, and the caller-owned per-person RNG object. Staff duty is derived from the existing typed schedule helper at the supplied time, matching the original local function. Do not introduce a generic context framework. The module may import typed catalog definitions and `build_options`; it must not move option eligibility policy out of `world.rules`.

## Preserved behavior

- Keep `world.bootstrap` as the public lookup location for `simulate_bootstrap_day`, bootstrap contract names, `_person_rng`, `_initial_history`, and the compatibility patch target.
- Preserve exact candidate order, option IDs, setting/pressure lookup, social-opportunity weights, weight rounding, `extra` candidate placement, random draw count/order, selected option and offered-weight payloads.
- Preserve bootstrap choice event kinds, actors, locations, payload fields and causal parents. Event emission, state mutation, activity execution, and final sort/assembly stay in the current nested callers.
- Preserve person-specific RNG identity and sequence, staff duty semantics, route calculation, ordering across concurrent SimPy processes, meal-window checks, and the live-start boundary.
- Do not change `world.rules.build_options`, ADR-0011/0049 behavior, intention/action packet handling, eligibility or product semantics.

## Behavior evidence and failure-first proof

Existing behavior tests exercise the complete path through `simulate_bootstrap_day`:

- `world.test_bootstrap.HotelBootstrapKnowledgeTests.test_bootstrap_simulates_distinct_guest_history_and_day_choices` exercises the moved selector through the public Run-creation path, requires a seeded day-outing event, and validates that regular selected choices correspond to their offered eligible pairs and activity/intention.
- `test_seeded_daytime_meal_work_replays_and_varies_across_seeds`, `test_meal_history_replays_and_varies_by_seed`, and `test_same_seed_replays_bootstrap_events_and_state` cover seeded selection, history and replay through observable event/state results.
- `test_display_name_changes_do_not_perturb_bootstrap_choices_or_history` and `test_same_seed_replays_bootstrap_events_and_state` cover RNG isolation and persisted replay.

Before moving source, prove the existing selector behavior test is sensitive: temporarily replace only the final weighted selection with first-candidate selection and run `test_bootstrap_simulates_distinct_guest_history_and_day_choices`. The regular candidate precedes the appended day-outing opportunity; this mutation should remove the required seeded outing event. Restore the selector and confirm the test passes. If the existing test does not fail because the fixture can select an outing without exercising the weighted path, add one narrow behavior test against the actual public bootstrap choice outcome with a fixed seed and regular/extra candidates. Prove that assertion fails under the same mutation, restore, and rerun it before moving source. Do not use the pre-shift meal-choice tests as proof for this helper; they exercise a different selector. Do not add a test that only checks imports/module shape.

## Validation and acceptance

1. The moved helpers have one-way dependencies and explicit inputs; no module cycle or ORM/SimPy dependency is introduced.
2. `simulate_bootstrap_day` remains the sole process/event owner; wrappers invoke the leaf without changing call order.
3. A test that reaches the moved selector fails under the first-candidate mutation for the stated selection outcome, and passes after restoration. If existing coverage is not sensitive, the new direct behavior assertion passes after restoration and fails under the mutation.
4. Focused validation reruns the failure-first selector proof and these five exact tests: `HotelBootstrapKnowledgeTests.test_bootstrap_simulates_distinct_guest_history_and_day_choices`, `HotelBootstrapKnowledgeTests.test_seeded_daytime_meal_work_replays_and_varies_across_seeds`, `HotelBootstrapKnowledgeTests.test_meal_history_replays_and_varies_by_seed`, `HotelBootstrapKnowledgeTests.test_same_seed_replays_bootstrap_events_and_state`, and `HotelBootstrapKnowledgeTests.test_display_name_changes_do_not_perturb_bootstrap_choices_or_history`. Then run the complete `world.test_bootstrap` module and the full serial Django suite on the exact candidate because the same choices are persisted by scenario creation.
5. Ruff and `git diff --check` pass for the exact candidate. Fresh source review confirms the weighted RNG draw sequence, option order, `extra` ordering, payloads/causality and retained process ownership.
6. Parent/JIT and source candidate are handed to the manager for PR #357; do not change the shared integration branch.

## Stop conditions

Stop this extraction if an explicit-input boundary would need to move option eligibility/product policy, change a typed option, alter RNG draw or candidate order, move event/causal ownership, expose mutable bootstrap internals, or create a second process/runtime owner. Keep the nested helpers in `world.bootstrap` and record a retain/defer with source/test evidence if the boundary is not one-way or the current tests cannot distinguish a real behavior regression.
