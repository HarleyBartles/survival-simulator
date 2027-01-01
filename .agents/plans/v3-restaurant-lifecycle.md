# V3 Restaurant Lifecycle Implementation Plan

> **For agentic workers:** Use the executing-plans skill to implement this plan task by task. Checkboxes track work completed in the delivering PR.

**Goal:** Give seated diners a voluntary, person-informed choice to continue waiting or leave after 15 simulated minutes, continue a selected meal into timed eating without a redundant singleton packet, and wake a hungry guest for a real known pre-service meal choice when closed service is the only food opportunity.

**Architecture:** SQL restaurant orders and absolute deadlines remain authoritative. The shared Run worker advances to durable restaurant and person decision boundaries. Typed owner packets expose the diner’s own patience and elapsed seated wait without kitchen state. A seated-leave choice reuses the existing durable restaurant return journey while ending the order and releasing its table and preparation slot. A ready meal continues into timed eating from the original applied meal choice when no other meaningful owner choice is due; genuine due alternatives remain selectable. Pre-opening hunger reconsideration is reconstructed from persisted Run schedule, owner-scoped schedule evidence, seed and applied choices, not a transient worker timer.

**Tech stack:** Django, MySQL, SimPy, Pydantic decision packets, the local API/MCP projections, and React/TypeScript.

**Execution strategy:** One capability-sized branch and plan. Keep the restaurant lifecycle as one integrated PR because the waiting deadline, prepared-meal continuation and closed-service wake share the same owner-choice and worker-recovery boundary. Use reviewable commits for planning/custody, state and choice contracts, and integrated lifecycle behavior. The session owner implements; final integration requires fresh independent review, required exact-head checks, PR merge and main fast-forward.

**Source direction:** User-authorized checkpoint 4 in `D:/survival-simulator-data/working/v3-sidechat-working-queue.md`, current main, ADR-0028, ADR-0031, ADR-0052, ADR-0073, ADR-0075, ADR-0086, ADR-0092 and ADR-0097. This plan records accepted direction; implementation must refresh source, migration, narrator and API/MCP contracts before each coupled change.

## Global constraints

- Add the behavior to the next first-hotel definition and ruleset. Keep the 15-minute intervals provisional. Do not add compatibility machinery solely to retain old disposable Runs.
- A diner seated without an arrived meal gets no reconsideration before `seated_at + 900`. At each due point the owner may continue for another 900 seconds or leave without eating. The choice reports actual elapsed seated time and the owner's patience, and never reports kitchen backlog, cook state or private coworker state.
- Preparation settlement at the exact same simulation second as a seated-wait review wins before choice generation. If the meal is ready first, retire the wait deadline. Eating remains timed; hunger and meal hydration effects retain their existing settlement rules.
- Seated-wait DecisionPackets explicitly set meal slot capacity and preparation duration to null to avoid unrelated kitchen configuration. Every other packet must retain both positive meal configuration values.
- Leaving releases the table immediately, ends or cancels unconsumed order work coherently, lets FIFO waiters progress, and starts the existing durable route to the saved return location. No benefit applies unless eating starts and reaches its existing completion boundary.
- A ready meal starts eating as continuation of the applied meal order when the diner/order/source choice remain valid and no other meaningful owner decision is due. If a real eligible alternative is due, expose it with the prepared meal in the same owner packet. Never auto-select that alternative, manufacture another choice, or bypass stale/order/location validation.
- When hunger is due but restaurant service is closed and no meal action is currently feasible, do not freeze a singleton `defer:hunger` packet. Keep pressure growth and all other real choices. A person who knows the saved schedule receives an individually staggered pre-opening reconsideration inside the existing 60-minute travel-and-wait lead; the engine revalidates at the boundary and never auto-travels. Do not infer that food is absent from facts the owner does not know.
- Use only persisted inputs for reconstructing opportunity and activity deadlines. Worker replacement, command retry and same-time ties must not duplicate choices, effects, event history, table claims or order ownership.
- Keep unrelated partial-meal interruption, proportionate hunger relief, start-time hydration, urgent-need interruption, schedule-default changes, preference calibration, broader food sources and unrelated singleton consolidation out of scope.

## Acceptance

- **Seated patience:** no prompt before 15 minutes; first prompt at exactly 15 minutes; packet includes actual elapsed wait and the person's patience; both continue and leave are applied; continued waits repeat only after another 15 minutes; an arriving meal retires the timer; leave releases a table and preserves truthful order/preparation outcome; a live meal arrival tied with review wins first.
- **Prepared-meal continuation:** a valid prepared meal with no other meaningful choice starts `EATING` at the preparation deadline from the original applied meal choice, without freezing or calling a singleton provider packet. The saved eating deadline survives owner replacement and effects apply exactly once. A stale/missing diner/order/source does not start eating. A genuine simultaneous alternative remains a person choice and can be selected without losing the ready meal or overlapping activities.
- **Closed service:** due hunger with no feasible meal action produces no singleton deferral packet; hunger continues to grow. A saved owner-known schedule produces a reconstructible individual wake in the last 60 minutes before the next opening. At wake, a real `meal:wait-for-service` action and eligible alternatives are available with route and schedule revalidated. New relevant owner-known information can make the choice available earlier. Sleeping or busy people are reconsidered at their next eligible decision boundary, without synchronized or repeated prompts.
- **Causality and surfaces:** events link seated review, continuation/leave, return travel, meal order, eating start and consumption to the correct owner choice. Narration stays within packet facts. API/MCP projections expose useful active seated-wait and meal deadlines without widening owner-choice knowledge. UI parsing and relevant rendering remain consistent.
- **Recovery:** replacement worker reconstructs each seated review, prep, return and eating boundary from durable state; exact ties are deterministic; applying or retrying a choice cannot double-release a table, cancel/refill an order twice, duplicate effects or lose the next wake.
- **Inventory:** classify actual singleton packets, provider bypasses and expected mechanical transitions. Handle ready-meal continuation and closed-service hunger; report other paths as assessed or deferred without creating a generic singleton framework.
- **Validation:** meaningful failure-first tests for each claimed behavior, focused Django/API/MCP/narrator/frontend checks, full required local checks, a bounded real System One observation if feasible, fresh independent exact-head review, required hosted checks, merged PR and fast-forwarded `main`. Live results are mechanics evidence, not frequency or preference calibration.

## Singleton and mechanical-boundary inventory

This inventory is scoped to current v3 meal and person-choice paths; it is not a generic singleton framework.

| Current path | Classification | Expected handling |
| --- | --- | --- |
| Ready prepared meal (`freeze_ready_meal_choice`) | Mechanical continuation when no other meaningful owner action is due; real owner decision when an alternative is due | Continue from the applied order choice into timed eating, or include the ready meal with the actually due alternative. Never issue a consume-only provider packet for definition 23. |
| Seated diner at the 15-minute review | Real owner decision | Continue for another 15 minutes or leave; expose only the diner's elapsed wait, patience and feasible return route. |
| Full restaurant table (`freeze_restaurant_wait_choice`) | Real owner decision | Wait for the existing bounded interval or return. On expiry, ask again whether to continue or leave; don't automatically send the diner away. |
| Open meal opportunity without hunger due | Real owner decision | Offer the meal with an explicit pass option. If hunger is due, retain a pressure deferral only when a real meal choice is feasible. |
| Hunger due while service is closed and no meal is feasible | No action exists yet, not a singleton choice | Omit `defer:hunger`; keep pressure growth. A guest with owner-known service hours gets an individually derived wake inside the existing one-hour lead and can voluntarily choose a feasible wait/travel action. Staff reconsider at existing break/off-shift boundaries; this slice adds no staff pre-opening wake. New relevant knowledge may make an ordinary eligible decision due sooner. |
| Meal travel, FIFO seat allocation, prep completion, eating completion, return travel and service close | Mechanical persisted boundaries | Reconstruct and settle from SQL in deterministic order. They do not create a provider request unless a separate meaningful owner choice is due. |
| Hunger, fatigue and recreation when their actions are feasible | Real pressure decisions with domain-specific alternatives | Keep each existing activity and purposeful deferral/competing option. Thirst remains a source-and-route constrained water choice without a generic singleton deferral. Do not suppress or auto-select these choices as part of meal continuation. |

The inventory is supported by `next_choice_available`, the guest/staff choice builders, worker boundary dispatch, restaurant settlement and the focused lifecycle tests. Other singleton paths remain outside this meal-specific disposition.

## Tasks

### Task 1: Establish plan and custody

- [x] Confirm current main contains the complete multi-slot work and canonical ADR/invariant/roadmap promotion.
- [x] Retire `.agents/plans/v3-multi-slot-cooking.md` and remove its sole inbound roadmap link in the same commit, replacing it with the integrated result and this successor slice.
- [x] Keep this plan active through implementation and its completing PR. Record implementation checkboxes in the delivering PR; do not create a later checkbox-only PR.
- [x] Add/refresh ADR-0098 for the chosen lifecycle semantics and update the ADR index and any materially affected invariant/roadmap guidance. Existing simulation invariants already require owner choice, causal ordering, durable recovery and close-before-seat ordering; this slice does not materially change that rubric.

### Task 2: Add the seated meal-wait deadline and owner choice

- [x] Add a nullable per-order seated reconsideration deadline and latest applied review choice reference, with a migration and constraints appropriate to the order lifecycle.
- [x] Set the first deadline on initial seating and FIFO seat allocation for the new definition. Clear it on preparation completion, order cancellation, return, or another terminal transition.
- [x] Add a typed choice packet for continue/leave, including the exact elapsed seated seconds, the person's patience, a truthful no-meal-arrived statement, the feasible return location and its route duration. Do not expose cook or kitchen facts.
- [x] Add the boundary to worker availability/advance and SQL reconstruction. Apply continue by saving `now + 900`; apply leave by releasing the table, cancelling unconsumed preparation if needed, starting durable return travel, and waking the next FIFO diner.
- [x] Add failure-first tests for exact 900-second timing, no early or repeated prompt, both responses, repeat interval, prep/review tie, meal arriving first, leave during preparation, immediate table reuse, correct event provenance and replacement-worker recovery.
- [x] Assess the API/MCP run projection and narrator option contract; update only the fields and user-facing surface needed to make the current durable state understandable.

### Task 3: Continue prepared meals and preserve real alternatives

- [x] Inventory all ready-meal singleton construction/dispatch and due alternative choices for guests and staff.
- [x] At preparation completion, continue valid meals into the existing timed eating state from the original applied order choice when no other meaningful owner choice is due.
- [x] If a genuine alternative is due, freeze one owner packet with the ready meal and the actual alternative; route selected actions to their existing handlers and leave the ready meal valid when another choice wins.
- [x] Preserve source-linked eating start/consumption events, table occupancy, hunger/hydration timing, staff return travel and exact-once settlement across worker replacement.
- [x] Add failure-first tests for ordinary continuation without a provider request, real competing choice, alternative selected, missing/stale source/order/diner, exact prep completion, worker replacement and no duplicated effects.
- [x] Update API/MCP/narrator consumers only where the added active state or source provenance requires it.

### Task 4: Schedule a known pre-opening hunger reconsideration

- [x] Inventory guest and staff hunger-due behavior while service is closed, including `next_choice_available`, frozen packet construction and hunger timers.
- [x] Suppress a hunger deferral when no meal action is feasible. Preserve any other currently meaningful choices and normal pressure growth.
- [x] Extend the current input-derived per-person meal opportunity boundary to the next known service opening's last 60 minutes, using only the persisted schedule, owner-scoped evidence and stable seeded attention. Preserve exact decision-loop behavior for asleep, travelling or otherwise occupied people.
- [x] At the boundary, validate the known opening, route, current state and attention; offer voluntary travel-and-wait only under existing ADR-0052 semantics. Recompute from durable SQL state after worker replacement and when relevant owner knowledge changes.
- [x] Add failure-first tests for closed/no-food no-packet behavior, ongoing hunger growth, person-specific wake times, timing at the one-hour edge, reconstruction, busy/sleeping guest reconsideration, new schedule knowledge, stale route/schedule and no duplicated/synchronized prompts.

### Task 5: Validate, observe and close out

- [x] Finish a source inventory of remaining actual singleton packets and transitions; classify each as a real choice, mechanical continuation, or deferred domain decision.
- [x] Run focused tests and user-requested verification. Use a bounded representative live System One Run only if it can answer the timing/choice mechanics without forcing choices. Preserve useful evidence with limitations; stop and investigate stalls or provider errors.
- [x] Verify new current Runs start and recover. If a schema change makes disposable Runs incompatible, inspect their evidence purpose and release state before using the named scoped cleanup procedure; preserve active/unreleased Runs and unrelated data.
- [x] Update this plan's completed implementation tasks, ADR index, roadmap, invariants and affected API/narrator/UI contracts in the delivering PR.

The delivering PR records the fresh exact-head review and required hosted checks. GitHub records the PR merge and `main` fast-forward; these integration events are not checklist items in this plan.

## Stop conditions

- Pause and ask the user only for a genuinely consequential unresolved product choice, scope expansion, unclear physical/return behavior that cannot be resolved from existing contracts, or explicit data-deletion/merge authority not already granted.
- Stop a live observation on unresolved command status, inconsistent snapshots, repeated no-progress boundaries or provider failure; reconcile with the original idempotency key and preserve partial evidence.
- Do not claim preference, attention-rate calibration or population-frequency conclusions from a finite live observation.
