# V3 Guest Meal Opportunity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a guest consider an open standard-meal service window before hunger reaches their personal tolerance, with an informed voluntary choice that survives worker recovery.

**Architecture:** Add definition-15 semantics under bootstrap ruleset v13, preserving definition 14 and earlier Runs. A guest's owner-scoped meal-schedule Evidence and saved Run windows ground the opportunity context; applied frozen choice packets and answers record whether the guest considered or passed each open window, so no separate opportunity table is needed. The existing meal journey remains authoritative for route, service, preparation, seating and consumption.

**Tech Stack:** Django, Pydantic decision packets, MySQL-backed Run and choice history, SimPy-owned v3 worker, Django `TestCase` and repository checks.

**Execution Strategy:** `manual` - the scenario version, choice lifecycle, worker scheduler and narrator projection share a small set of tightly coupled ownership seams; implement them serially in one branch and review the whole diff.

**Spec:** User-authorized goal in this session; durable choices are recorded in ADR-0086 and this plan. Existing contracts in ADR-0049, ADR-0060, ADR-0073, ADR-0075, ADR-0080 and ADR-0085 remain in force.

## Global Constraints

- Only definition 15 / `v3.declared_hotel.v13` gains hunger-independent guest meal opportunities; earlier definitions retain their saved behavior.
- Offer a meal only during a saved open service window, from an eligible guest location, and revalidate those conditions under the Run lock when selected.
- Only a guest's own known schedule Evidence may supply opening, closing and next-service facts.
- A guest can pass an early meal opportunity; no meal is forced and no food effect occurs before completed consumption.
- Preserve existing hunger initialization, staff meal eligibility, sleep behavior, active journeys, route/access rules and close-before-seating semantics.
- Do not add schema state when the durable frozen choice packet and applied answer already identify a considered opportunity.

## Review Focus

- A service opening must wake the worker and offer a choice even when the guest has no due pressure; no guest is awakened from sleep.
- A guest who passes or chooses another intention is not repeatedly prompted during that same meal window, including after worker reconstruction.
- Choosing obtain-food in an intention phase must still lead to its meal/pass action phase rather than prematurely consuming the opportunity.
- Closed service, expired/stale packets, missing schedule knowledge, inaccessible location, active restaurant work, sleep, and active recreation must not create or admit an early meal.
- The packet and narrator must report only owner-known schedule facts, current hunger, and conditional completed-meal effects, without predicting service success.

---

### Task 1: Version definition 15 and record the product contract

**Files:**
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/meal_schedule.py`
- Modify: `world/codex.py`
- Modify: `docs/decisions/0054-curated-versioned-scenario-definitions.md`
- Create: `docs/decisions/0086-v3-guest-meal-opportunities.md`
- Modify: `docs/decisions/README.md`
- Test: `world/scenarios/tests/test_scenario_manifest.py` and focused v3 creation tests

**Interfaces:** Definition 15 inherits definition 14 with ruleset `v3.declared_hotel.v13`; all existing v3 capabilities remain enabled. Add `run_supports_first_hotel_guest_meal_opportunities(run)` for exactly that persisted identity. Meal windows continue to come from saved effective settings.

- [ ] Add a definition-15 creation and gating test; prove definition 14 does not enable the new opportunity and definition 15 pins ruleset v13.
- [ ] Run the focused tests and confirm the catalog rejects definition 15 and lacks the capability gate.
- [ ] Add ADR-0086: one voluntary opportunity per guest and service window, while later genuine hunger pressure remains eligible; owner knowledge and existing restaurant validation remain authoritative.
- [ ] Add v15 to inherited capability gates and persisted meal-window setup without rewriting prior definitions or changing hunger initialization.
- [ ] Prove definition-14 and definition-15 bootstrap settings differ only by the declared new versioned behavior and preserve the same meal schedule and hunger starting state.

### Task 2: Add a typed, informed guest choice

**Files:**
- Modify: `world/codex.py`
- Modify: `world/v3/choices.py`
- Modify: `world/v3/narrator_contract.py`
- Create: `world/v3/test_guest_meal_opportunity.py`

**Interfaces:** Add `MealOpportunityDeclineOption` with `service_window`, reason, label and zero duration; include it in `DecisionPacket.options`. For definition 15, a standard meal option identifies its saved `service_window`. Packets include saved `meal_service_windows` only when the guest has owner-scoped schedule Evidence, plus current effective hunger and the existing completed-meal effect definitions. The option reason states the current window, next service, current hunger, and that hunger reduction/hydration occur only if a standard meal is served and eaten.

- [ ] Write packet tests for below-tolerance breakfast availability, current and next service facts, current hunger, conditional meal effects, owner knowledge and typed pass option.
- [ ] Run them and confirm current choice generation still gates the meal on hunger and the packet omits the requested context.
- [ ] Add behavior coverage for explicit pass, another selected intention, and food-intention continuation to an action phase.
- [ ] Add definition-14 and unknown-schedule negative cases proving the new context and early opportunity do not leak into older or uninformed Runs.
- [ ] Update narration allowlists and reason projection so Qwen receives the same owner-known schedule and conditional choice facts; prove the narrator input excludes foreign Evidence and hidden Run state.

### Task 3: Schedule, suppress repeats and revalidate admission

**Files:**
- Modify: `world/v3/worker.py`
- Modify: `world/v3/choices.py`
- Modify: `world/v3/meal_schedule.py` only if a boundary helper is needed
- Test: `world/v3/test_guest_meal_opportunity.py`

**Interfaces:** Add a pure/query helper that determines whether a guest has an unconsidered open meal opportunity from saved schedule, location and applied choice history. Definition-15 choice resolution accepts `meal:standard` without a hunger threshold only when the same guest knows the schedule, the exact service window remains open, and existing journey prerequisites still pass. The pass option is admitted only for its still-open named window. Existing due-hunger and closed-window wait paths keep their current rules.

- [ ] Prove a new meal choice is due at service opening with hunger below tolerance and no other pressure timer.
- [ ] Prove a pass or non-food intention is recorded by its applied packet and does not prompt repeatedly in the same service window; prove a new service window can offer again.
- [ ] Prove an obtain-food intention does not suppress the subsequent meal/pass action packet.
- [ ] Prove a frozen early meal is rejected after the window closes or after owner schedule/location prerequisites are removed, while a due-hunger definition-14 control keeps its existing validation.
- [ ] Schedule meal-service openings in `advance_one`; prove sleep, active recreation and active restaurant journeys are not interrupted, and an eligible guest can choose after their existing activity completes while service remains open.
- [ ] Add a replacement-worker test that reconstructs after an applied pass and does not create a duplicate opportunity.

### Task 4: Verify the meal journey and update current disposition

**Files:**
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Test: focused v3 meal, choice, scenario and migration checks selected from the final diff

- [ ] Run focused tests and demonstrate a targeted mutation to remove the service-opening boundary or the version-15 hunger exception makes the intended behavior test fail; restore the source.
- [ ] Run the requested relevant repository checks and inspect actual persisted choice, order, meal-completion and close-boundary state in a bounded mechanics journey when the configured environment allows it.
- [ ] Confirm no early choice changes hunger/thirst; only existing completed meal consumption applies its effects, and service close still precedes seating while seated meals finish.
- [ ] Update the feature map and v3 roadmap with versioned mechanics and evidence limits; make no hunger-seeding or behavioral-frequency claim.
- [ ] Review implementation against ADR-0049, ADR-0060, ADR-0073, ADR-0075, ADR-0080, ADR-0085 and ADR-0086; obtain fresh independent review and exact-head checks before integration.

## Stop Conditions

- Stop if an opportunity cannot be recorded from durable applied choice history without conflating an intention selection with an action decision.
- Stop if schedule details cannot be delivered owner-scoped without adding private or unobserved Run state to the person's context.
- Stop if service-opening scheduling would wake sleepers or alter existing meal close ordering.
- Keep staff meal opportunities, initial hunger seeding, meal quality/satiety, population calibration, room service, and staff breakfast policy outside this slice.
