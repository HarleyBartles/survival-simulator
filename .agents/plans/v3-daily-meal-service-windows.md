# V3 Daily Meal Service Windows Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Add breakfast, lunch, and dinner windows to new first-hotel v3 Runs while preserving the standard meal journey, person agency, privacy, and historical Run semantics.

**Architecture:** Add immutable definition-5 Run semantics with the three windows persisted in the existing versioned `Run.v3_configuration`. Keep the legacy `Run.schedule` contract unchanged because its window durations and validation differ. Reuse v3 hunger choices, restaurant travel/seat/order lifecycle, the existing `MEAL_SERVICE_SCHEDULE` Evidence predicate and check-in event, owner-scoped Qwen narration, and the fenced Run worker; add only the durable closed-window wait boundary needed to let a person choose the next known opening.

**Tech Stack:** Django, MySQL, Pydantic decision packets, the existing v3 Run worker and SimPy runtime, scenario manifests, typed `Evidence`, and Qwen/D1 adapter.

**Execution Strategy:** `executing-plans` - the rules share the current Run-first persistence and time-ordering seams; one owner should implement and verify the integrated boundary before independent whole-change review.

**Spec:** [ADR-0073](../../docs/decisions/0073-v3-daily-meal-service-windows.md)

## Global Constraints

- Definition-3 and definition-4 Runs retain saved all-day v3 meal behavior; historical Runs and events are not rewritten.
- Definition-5 service windows are breakfast 07:00-09:00, lunch 12:00-14:00, and dinner 18:00-22:00 in simulation-local seconds; windows are half-open.
- The meal remains one standard meal. Do not add menu, stock, spoilage, or cook-skill behavior.
- Hunger grows from each person's persisted profile and creates an optional choice at personal tolerance; no schedule forces a person to eat.
- A closed-window wait creates no order, seat claim, preparation, portion, served event, or hunger effect; opening leads to a fresh owner choice.
- At exact close, close precedes seat allocation. Unseated people reconsider; already seated orders and meals finish durably after close.
- A guest or staff member may choose to travel and wait for the next opening only when that opening is no more than 60 simulated minutes away at choice time. The wait is voluntary and ends at opening with a fresh owner choice.
- An unseated diner already at the restaurant returns durably to their saved room or work location before receiving a fresh choice; a diner whose outbound travel has not arrived remains at the origin.
- Only a person's own relevant schedule Evidence may reach their D1/Qwen packet; hidden or other-person state remains excluded.
- Restaurant decisions and mechanics stay engine-owned. Qwen presents only existing eligible options and supplied owner-scoped facts.
- Cooking remains demand-backed; job title, hunger, and open windows alone do not force staff work.

## Review Focus

- Legacy Run or manifest version: verify definitions 3 and 4 do not gain new schedule eligibility, terms, or events.
- Exact opening/closing tie: verify close wins before any seat/order creation and queued owners get one fresh choice.
- Worker replacement during a closed-window wait or seated order: verify persisted absolute deadlines are consumed once with no duplicate order, event, or hunger effect.
- Private schedule knowledge: verify a guest receives initial/check-in schedule Evidence only for themselves and Qwen gets it only when the frozen context makes it relevant.
- Staff demand: verify standard-meal eligibility follows windows while cook duty and accepted orders retain their current demand-backed continuity.

---

### Task 1: Version the scenario and persist daily windows

**Files:**
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/hotel.py`
- Modify: `world/runs/setup/views.py` (only if new default schedule details must be exposed)
- Modify: `world/mcp/server.py` and `world/test_mcp_server.py` (only to assert the existing create flow returns the effective saved v3 configuration)
- Modify: `world/v3/tests.py`
- Modify: `world/v3/projections.py` (only if Run detail must expose the effective persisted schedule)

**Interfaces:** Definition 5 uses a strict v3 meal-window model serialized under `Run.v3_configuration.effective_settings.meal_service_windows`; definitions 3 and 4 remain on their current paths. Reuse shared interval validation and existing meal window IDs/labels where compatible, but keep this v3 model separate from `RunSchedule` because legacy window durations and validation differ. Resolve exact half-open second ranges from ADR-0073 at Run creation and preserve them with the scenario definition identity.

- [x] Add failing tests that definition 5 persists the exact three windows in `v3_configuration.effective_settings.meal_service_windows` and setup, API, and MCP create responses report the effective saved values, while legacy `Run.schedule` defaults and validation remain unchanged.
- [x] Add failing tests that definition 3 and definition 4 Runs retain all-day behavior and their saved manifest is unchanged.
- [x] Run those focused tests to prove they fail on the current behavior.
- [x] Implement version-gated scenario schedule resolution and persistence, including exact opening/close and cross-midnight validation rules for this fixed schedule.
- [x] Run the focused manifest, persistence, and API tests.

### Task 2: Make meal eligibility and waiting follow the windows

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/restaurant.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/runtime.py`
- Modify: `world/models.py` and migrations only if a durable wait field or typed row is required by existing activity persistence
- Test: `world/v3/tests.py`, `world/v3/test_staff_meals.py`

**Interfaces:** Keep `meal:standard` and its existing order contract. A definition-5 closed-window choice creates a distinct person-owned `V3MealServiceWait`; it persists travel route, owner-choice source, opening time and phase deadline, then reconstructs under the existing Run-locked snapshot and worker fence. Completing travel-and-wait freezes a fresh ordinary choice. Definitions 3 and 4 use current continuous eligibility. Staff meal eligibility uses the same windows without changing their existing hunger and duty rules.

- [x] Add tests for personal hunger choice during open service, before the first future window, between windows, and after dinner close; assert deferral/eligible alternatives remain and no person is forced to eat.
- [x] Add failure-first coverage that closed-window travel/wait cannot create an order, table claim, preparation, served event, or hunger reduction.
- [x] Add a failure-first close-boundary test that closes outbound travel and table wait before seating, returns an unseated diner, lets accepted preparation complete after close, and writes one choice-linked close event per unseated diner.
- [x] Add exact-boundary tests: opening completes the wait then prompts the owner; closing ends travel/seat wait before seat allocation and preserves already seated preparation/eating. The exact-close test also ties outbound arrival and a table-wait deadline to closing.
- [x] Add same-time capacity/FIFO contention for multiple independent people at opening. Closing intentionally runs close-before-seat, so there is no valid same-time FIFO allocation after the service boundary; the exact-close test verifies unseated journeys close before seating.
- [x] Add staff tests showing staff meal eligibility follows windows while work acceptance remains explicit and cooks have no forced task without valid demand.
- [x] Assert one `v3.restaurant.meal_closed_before_seating` event links to each originating meal choice through replacement-owner recovery; assert no closed diner is seated or served and no hunger relief is awarded.
- [x] Implement a typed durable person-owned wait lifecycle using current runtime snapshots, SimPy timers and worker fencing; do not add another simulation engine or generic scheduler.
- [x] Exercise two independent guests whose waits share the same opening boundary; a replacement owner restores and completes both waits once, then offers each guest a fresh choice without creating an order.
- [x] Exercise three simultaneous diner arrivals at opening with one table; the first is seated, the remaining two queue, and releasing the table seats the earliest waiter while capacity remains one.
- [x] Run focused restaurant, worker/runtime, and staff-meal tests.

### Task 3: Make schedule knowledge explicit at bootstrap and check-in

**Files:**
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/checkin.py`
- Modify: `world/v3/choices.py`
- Modify: `world/v3/projections.py`
- Test: `world/v3/tests.py`

**Interfaces:** Reuse `Evidence`, `EvidencePredicate.MEAL_SERVICE_SCHEDULE`, and the existing `meal_service_windows_for` projection. Definition-5 in-house guests and Receptionists receive scenario-source own schedule Evidence effective and learned at Run start without a fabricated event. A completed definition-5 check-in communicates the persisted schedule facts only from the Receptionist's owner-known Evidence and creates recipient-owned guest Evidence linked to the existing communication event. Earlier definitions keep their current check-in communication.

- [x] Add failing tests distinguishing saved Run schedule from owner knowledge and initial Evidence from in-simulation communication.
- [x] Add a check-in test proving the arrival guest receives the schedule only at completed communication, while an internal room reservation or incomplete service does not communicate it.
- [x] Add a test proving the Receptionist can communicate only the schedule fact they personally know and schedule Evidence is not copied from another staff or guest owner.
- [x] Add privacy tests proving another person's schedule Evidence and private facts never enter a guest's all-people projection or D1 packet.
- [x] Implement typed, bounded schedule Evidence using current event and source contracts; do not add a parallel knowledge store.
- [x] Run focused check-in, Evidence, and projection tests.

### Task 4: Pass only relevant known schedule facts to Qwen and recover boundaries

**Files:**
- Modify: `world/v3/narrator_contract.py`
- Modify: `world/v3/presentation.py` only if prompt/version text needs alignment
- Modify: `world/v3/runtime.py`
- Modify: `world/v3/worker.py`
- Test: `world/v3/tests.py`

**Interfaces:** Qwen receives a person's own saved schedule Evidence only when the frozen situation or already-eligible meal choice makes the hours relevant. Reuse the existing narrator Evidence filter and meal schedule typed meaning. SQL remains authoritative for schedule lookup, eligibility, activity deadline, order, resource claim, and outcome.

- [x] Add falsifiable narration tests: known schedule appears for a relevant meal choice; an unknown, other-person, or internal Run schedule is not substituted into the scene; irrelevant choices receive no schedule dump; reported check-in facts retain source uncertainty.
- [x] Add recovery tests replacing the worker during pre-service travel/wait and at exact opening; assert one persisted deadline and completion event.
- [x] Verify exact-close replacement recovery and seated order completion through the close-boundary test.
- [x] Verify a replacement owner restores and commits the exact return and seated-preparation deadlines after close, with one return event and one preparation outcome.
- [x] Verify legacy definitions 3 and 4 continue without schedule terms or behavior changes using explicit definition-4 setup, choice, and schedule-boundary coverage.
- [x] Implement relevance-gated owner Evidence projection.
- [x] Reconstruct all new deadlines from a coherent Run-locked snapshot under existing fencing.
- [x] Run focused narration, runtime, worker, and legacy compatibility tests.

### Task 5: Align durable contracts and verify the integrated capability

**Files:**
- Modify: `docs/decisions/README.md`
- Modify: `docs/v3/first-hotel-invariants.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: this plan with completed steps and final scope notes

- [x] Update v3 invariants with definition-5 windows, knowledge, close ordering, bounded waiting, and preservation of older definitions.
- [x] Update the roadmap and v2 feature-map disposition with the actual version-gated behavior and active evidence state.
- [x] Run focused tests, full local serial and parallel Django suites, frontend suite/build/lint, and all four exact-head hosted checks. A bounded scripted live Run covered a service opening, dinner close, staff/guest choices, and worker replacement.
- [x] Inspect persisted Run manifest, owner-scoped choices/Evidence/events, order/seat/preparation state, scripted provider destination, and worker-replacement receipt. No unseated order was present at live close; exact-boundary behavior is covered by deterministic worker tests. Do not equate Run status alone with acceptance.
- [ ] Obtain fresh independent review of the complete exact-head diff and resolve findings before handoff.

**Stop conditions:** Stop implementation and surface the issue if the existing activity/runtime contracts cannot persist a person-owned next-opening wait without introducing a parallel scheduler; if an invariant requires changing definition-3/4 behavior; if exact close ordering cannot be made deterministic under the Run lock; or if relevant schedule knowledge cannot be delivered without exposing hidden state. Do not expand into menus, parties, or another food service.
