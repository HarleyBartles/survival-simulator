# Bootstrap offsite meal process JIT

Status: active implementation JIT, refreshed against exact `main@dac261353ea14ed429ebdbff25a192836add77e9`.

## Goal

Move the nested offsite-meal SimPy generator from `world.bootstrap.simulate_bootstrap_day` into the scenario-owned `world/scenarios/offsite_meal.py` module. Keep `simulate_bootstrap_day` as coordinator and retain its existing two generator call sites. This is a behavior-preserving extraction, not a new simulation process, event, policy or scheduling phase.

## Exact source boundary and caller correction

At the exact base, `world/bootstrap.py:199-268` defines `offsite_meal(profile, meal_window, latest_completion_at, decision_parent)` inside `simulate_bootstrap_day`. Repository search finds exactly two `yield from offsite_meal(...)` call sites, at lines 478 and 565. The first is in `guest_process`'s `same_day_checkin` branch. It is not inside `hotel_routine`, despite the assignment's initial label. The second is in the resident guest day-outing branch. `hotel_routine` has no direct offsite-meal call; it owns on-property options and restaurant meal service. Keep this distinction explicit and preserve these actual caller relationships.

The process currently:

1. Resolves a named bootstrap meal window and the codex duration, constrains a seeded per-person meal-time draw to the open window and caller's latest completion, waits on the caller's existing SimPy environment when needed, then accrues the same mutable person state.
2. Checks current hunger against the codex offer threshold, computes the existing meal/skip weights, and consumes the existing per-person RNG's next `random()` draw. It emits a need-grounded choice whose causal parent is the caller-provided `decision_parent`.
3. On selection, mutates the same profile intention fields, emits ACTIVITY_STARTED with the existing prior-meal reference, waits on the same environment for the codex eat duration, accrues and changes hunger, emits ACTIVITY_COMPLETED, and updates `_last_meal_reference`.
4. When the resulting hunger is below threshold, emits INTENTION_COMPLETED with the existing causal link and clears the same intention state. On skip, it returns the choice key without meal-state mutation.

### Explicit module interface

Use a module-level generator with explicit collaborators, such as:

`offsite_meal(profile, meal_window, latest_completion_at, decision_parent, *, env, rng, meal_windows, emit, accrue)`

Pass `env` as the exact existing environment, `rng` as `rngs[profile["code"]]` (the same object, not a clone or newly seeded stream), `profile` as the existing mutable dictionary in `people`, `meal_windows` as the already resolved `bootstrap_meal_windows`, and the existing `emit` and `accrue` callables. Import static activity, intention, pressure and event definitions from their current canonical modules. Do not import `world.bootstrap` from the new module. Do not copy state, create an environment, schedule a separate SimPy process, change generator/yield boundaries, reorder random draws, or move caller-owned routing/outing/check-in logic.

The scenario coordinator retains the closures that own event-list append/key allocation and pressure integration. The new generator delegates to those callbacks at the same points as today. Its return value remains the meal completion key when a meal completes, the choice key when the person skips, and `None` when the time/need gate prevents an offer. Both callers retain their existing update of the next causal parent from a non-null returned key.

## Contracts to preserve

- The two actual caller paths remain distinct: same-day guest check-in carries the prior wake/meal decision chain into check-in; resident day outings carry the outing-start and any earlier offsite-meal outcome forward. A skipped meal returns its choice key, which remains the next parent when the caller continues through later windows.
- Seeded time and choice variation remain reproducible for a fixed seed and vary across the existing seed samples. The extraction must make no extra RNG draw or alter per-person stream identity/order.
- SimPy wait points, environment identity, completion times, profile intention and pressure mutations, `_last_meal_reference`, event keys/order, payload values, locations, actors and causal parents remain unchanged.
- Meal choice is need-grounded, the offsite event location remains unmapped to a hotel location, meal time stays within a declared breakfast/lunch window, and the event/history chain remains inspectable.
- Existing same-day check-in, day outing, distinct guest history/day choices, staff shift/meal and ordinary mixed bootstrap behavior remain intact. No Run construction, service, engine or manager-owned parent/map changes are in scope.

## Test map and disposition

Only `world/scenarios/tests/test_bootstrap.py` is in the source-test edit scope. Preserve all current independent assertions; do not delete or merge tests to reduce the method count.

| Existing behavior test | Contract retained or extended |
| --- | --- |
| `HotelBootstrapKnowledgeTests.test_meal_history_replays_and_varies_by_seed` | A fixed seed reproduces offsite/on-property meal history and another seed changes it. |
| `HotelBootstrapKnowledgeTests.test_guest_outside_during_meal_window_does_not_eat_at_hotel` | An outing overlapping lunch does not create an on-property restaurant meal before the planned return. |
| `HotelBootstrapKnowledgeTests.test_offsite_guest_meals_are_need_grounded_and_stay_off_hotel_map` | Offsite completed meals are need-grounded, timed within the declared windows, unmapped to a hotel Location, and have a resolvable cause. Strengthen this existing behavior test to distinguish the actual same-day check-in and day-outing call paths, and trace each offsite choice/start/completion back to its expected initiating event chain. Require evidence from both caller paths in a deterministic seed range. |
| `HotelBootstrapKnowledgeTests.test_bootstrap_simulates_distinct_guest_history_and_day_choices` | Persisted bootstrap includes distinct guest history and a day-outing choice/outcome. Keep this separate from process-level event-chain assertions. |
| `HotelBootstrapKnowledgeTests.test_display_name_changes_do_not_perturb_bootstrap_choices_or_history` | Identity/name changes do not perturb seeded mechanics, choices or history. |
| `HotelBootstrapKnowledgeTests.test_same_seed_replays_bootstrap_events_and_state` | Full event and state replay remains exact for the same seed. |
| Existing staff commute/pre-shift meal and staff timing tests | The shared helper's same-day-check-in call behavior does not perturb staff call ordering, timings or causal chains. |

The only proposed behavior-test change is the additional observable causal-chain assertion in the existing offsite guest meal test. Prove the new assertion is sensitive with a temporary, targeted mutation that severs or replaces one caller's `decision_parent`; it must fail for the expected causal-chain assertion. Restore the source and confirm the test passes. Keep the existing suite and its other independent assertions intact. Existing replay/variation tests supply RNG parity evidence; do not add a test that only freezes code shape or repeats those outcomes.

## Implementation and validation

1. Recheck this source map, both caller chains, and test semantics at the exact base. Confirm no other offsite-meal call sites and no test patch targets for the nested local helper.
2. Obtain fresh independent exact-plan PASS before source or behavior-test edits.
3. Move the generator body to `world/scenarios/offsite_meal.py`, pass only its explicit collaborators, and update the two existing `yield from` calls to pass the existing environment, per-person RNG, meal windows, event callback and accrual callback. Preserve call order and arguments.
4. Strengthen the existing offsite causal-chain behavior assertion for both actual call paths. Run the focused bootstrap suite and the relevant same-day check-in, day-outing, replay, staff meal and adjacent guest-history/day-choice tests. Perform the targeted causal-parent mutation, observe the intended failure, restore it, then verify the final test passes.
5. Run applicable Ruff, Django check, compile checks for touched modules, relative plan-link validation and `git diff --check`. Do not create an operational Run or study arm and do not call providers/models. Use only an owner-isolated test helper if the Django tests require one; clean and verify only the exact helper created for this worktree.
6. Obtain fresh independent exact-diff PASS on the complete owner commit chain. Resolve findings and repeat affected validation/review until the final diff is clear.

## Custody and scope

The assigned source base contains the merged scenario Run-construction modules from PR #372 and the prior `.agents/plans/scenario-run-construction-decomposition-jit.md`; the constructor plan's full scope is implemented in that base. The exact owner base also still contains the old child-plan link in `scenario-definition-and-authoring-jit.md`. Before this slice's first substantive commit, the manager merged PR #373 at `57d153db5cc6e9171cda55598f587bc71c67563c`, confirmed its diff was documentation/map only, and retired that completed constructor JIT with the inbound link cleanup on current main. This owner branch intentionally remains based on assigned `dac261` source because the merged changes do not overlap bootstrap behavior. Do not restore the retired JIT or its link, duplicate the manager's custody change, or edit the common parent/map. When these commits are cherry-picked onto the current PR #374 base, the manager's merged retirement and link cleanup remain in effect. This standalone JIT records the new bootstrap-process capability and does not treat the earlier constructor plan as current authority.

No ADR change is indicated: this move preserves [ADR-0016](../../docs/decisions/0016-rules-driven-hotel-lead-up.md), the persisted replay and history contract in [ADR-0003](../../docs/decisions/0003-record-runs-for-replay-and-intervention.md), and the time, replay and causal-link constraints in [the v2 simulation invariants](../../docs/v2/simulation-invariants.md). Do not claim additional product decisions or experimental evidence.

## Stop conditions

- Stop the extraction if an accurate module boundary would require cloning or replacing the shared environment, RNG, profile/history state or event/accrual ownership, or if generator scheduling/order cannot remain identical. Preserve the nested process and finish only the assigned substantive bootstrap test reconciliation with distinct behavior contracts intact.
- Stop if preserving either actual caller's causal chain requires changing event semantics, prior history, day-outing/check-in behavior, a schema/API contract or another owner's source surface.
- Do not edit scenario Run construction, service or engine code, the manager-owned decomposition parent/map, or execute a Run/study/provider/model call.
