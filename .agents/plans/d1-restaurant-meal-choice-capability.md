# D1 Restaurant Meal-Choice Capability Plan

> **For agentic workers:** use the repository's plan execution guidance. This is one capability-sized slice; do not create helper-level plans.

**Goal:** Move the person-scoped guest meal-choice projection out of the general D1 composer into the restaurant domain while preserving its frozen options, order, eligibility, and applied Activity outcome.

**Architecture:** `world.rules.build_options` remains the general composer and owns common boundary composition and packet freezing. A pure restaurant-owned projection consumes the current person's already-scoped facts and typed meal schedule context, producing guest meal-seat-wait, pre-service-wait, and ordinary eat choices at the same composition points and in the same order as today. Choice application continues through the existing public service path; the restaurant package owns meal-specific revalidation already present in `meal_wait_choices.py`, while generic Run transaction, choice freeze, and Activity persistence stay unchanged.

**Tech Stack:** Python, Pydantic typed decision options, Django test database.

**Spec:** [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md), [ADR-0031](../../docs/decisions/0031-purposeful-meal-seat-waiting.md), [ADR-0049](../../docs/decisions/0049-composable-intention-and-action-decisions.md), [simulation invariants](../../docs/v2/simulation-invariants.md).

**Execution Strategy:** `manual`, with one cohesive extraction and behavior journey.

## Global Constraints

- D1 choices are built from the current decision owner's known, reachable, accessible opportunities and persisted schedule/pressure facts.
- Preserve exact typed option meaning, IDs, labels/reasons, ordering, service-window values and frozen packet behavior.
- A pre-service meal wait is travel and waiting only; it creates no order or seat claim. Selecting ordinary eat creates an Activity; the order is created only through the existing atomic service-entry mechanics.
- Meal windows remain half-open; schedule-aware waiting remains bounded by the configured lead and current route evidence.
- General D1 composition/freeze, Run/runtime coordination, order persistence and `world/test_services.py` are out of scope.
- No provider/model call or operational simulation Run.

## Review Focus

- A guest cannot receive a meal option based on a restaurant the owner does not know, cannot reach, or cannot access.
- Closed/open meal windows and lead-time/route evidence select the correct typed option without generating an order early.
- Refactoring does not reorder guest meal choices relative to other frozen D1 options or change stable IDs.
- A selected frozen eat option reaches a real persisted Activity through the existing boundary-application path; downstream order creation remains covered by the existing service-entry test.

## Exact-base source and artifact audit

Base is exact `main@05cdbcfe1c49e9e7ff56806159dfb6ba23b95e8a`.

The predecessor `.agents/plans/d1-incomplete-history-staff-work-jit.md` specified the incomplete-history staff-work acceptance. Its complete scope is delivered in this exact base: `world/test_staff_offers.py::test_new_worker_accepting_carried_cleaning_obligation_starts_full_new_attempt` proves the owner-only frozen packet and full-duration new attempt while preserving the interrupted Activity; `world/test_rules.py::test_guest_room_cleaning_is_suppressed_when_the_room_is_unknown_unreachable_or_inaccessible` proves independent target access/knowledge/route suppression; ADR-0059 and simulation invariant 18 carry the accepted durable contract. Repository search found no inbound links to the predecessor plan. The completed predecessor is retired in this successor change, and Git history preserves its content.

The source boundary is the guest meal-choice portion of `world/rules.py::build_options`: meal-seat continuation, schedule/window/route-gated pre-service wait, and ordinary guest `eat` choice. General location knowledge/reach/access filtering, non-meal activities, staff break meals, party-meal options, packet freezing, and choice application remain where they are. `world/restaurant/meal_wait_choices.py` already owns pre-service and seat-wait application-time revalidation. `world/restaurant/order_persistence.py` owns committed order persistence. A pure projection may live in `world/restaurant/decision_options.py` only if it can preserve this order and avoid importing `world.rules` or querying the database.

Existing behavior evidence includes `world/test_rules.py::MealWindowEligibilityTests` (window boundaries, lead/route gating, stable option IDs and typed packet), `world/restaurant/test_meal_wait_choices.py::PreServiceMealWaitTests` (frozen wait validation and application, no premature order, arrival at opening, and a later voluntary eat option), and read-only `world/test_services.py::test_selected_meal_keeps_its_window_on_the_travelling_activity` (ordinary frozen eat application). Do not change `world/test_services.py`; add the missing applied-outcome journey in a restaurant-owned test module by using the existing public freeze/apply/advance operations.

## Observable acceptance

1. For a guest, preserve the existing set and relative order of restaurant meal-seat continuation, pre-service wait, and ordinary eat choices in the frozen packet. Preserve stable IDs, typed fields, window, opening time, route estimate, intention, activity code and reasons.
2. Meal options remain owner-scoped and require current owner-specific location knowledge, route reachability and role access through the general composer. A closed window may offer a pre-service wait only when the setting enables it, the next opening is inside the configured lead, the owner has the required pressure, and the current route estimate exists. An open window offers voluntary eat. Pre-service wait alone creates neither `MealRequest` nor seat claim.
3. Preserve decision phase and frozen-packet semantics. The selected ordinary eat choice remains associated with the same frozen `DecisionRequest`; boundary application starts the same eat Activity with the selected service window and causal decision. It creates no order at choice time. Existing service-entry coverage in `world/test_services.py` remains unchanged and owns the separate atomic request-creation contract.
4. Keep staff break meal options, party-meal choices, and all non-meal activity choices unchanged. Preserve all existing focused eligibility/application tests unless the audit proves exact duplication; do not weaken distinct route, access, timing, owner-scope, stale-choice, interruption or no-premature-order coverage.
5. The new applied-outcome test must be sensitive to the restaurant projection actually contributing the frozen eat option. Temporarily suppress that projected option, confirm the journey fails because the expected frozen choice is absent, restore it and rerun green.

## Implementation and validation

1. Finish the source map of `build_options` and compare exact old/new composition points and output order. Confirm the projection input is only the current person's facts and there are no DB queries or cross-domain imports.
2. Commit this capability plan and obtain fresh exact-plan review before production or test behavior edits.
3. Implement the pure restaurant-owned projection and wire it into `world.rules.build_options`, keeping common location filtering and general packet construction in `rules.py`. Add a restaurant-package frozen-choice-to-persisted-Activity test using the existing boundary-application path. Leave `world/test_services.py` untouched.
4. Run `python manage.py test world.test_rules world.restaurant.test_meal_wait_choices` and the new/changed restaurant journey test (or the smallest equivalent module command). Run Django checks and `git diff --check` if available. Apply the targeted temporary suppression mutation to the projected eat choice, observe the journey fail for the intended missing option, restore source, and rerun the focused suite.
5. Request a fresh read-only exact-diff review, fix any findings, rerun affected checks, and hand the reviewed commit chain, exact base/head, mutation evidence, retained-test map and resource status to the manager for the rolling integration.

## Stop conditions

Stop and revise the plan if preserving candidate order requires changing packet contract/version, if owner-specific access/knowledge or route evidence cannot be passed without a generic-composer dependency cycle, if a real applied-outcome journey requires editing a forbidden coordinator/test file, or if the extraction changes order creation, service windows, table allocation or choice authority. Report the exact interface or source conflict rather than introducing an adapter or behavior change.
