# Stage 5 JIT: Schedule-aware pre-service meal waiting

Status: design and implementation plan only. No behavior change is authorized by this plan.

## Goal and bounded question

Let a guest who knows the run's meal schedule voluntarily decide to travel to the restaurant before a known opening, when that opening is within the configured look-ahead lead measured from the decision time. The decision packet may include a route-derived travel-time estimate when available. The estimate informs the guest; the engine must not use estimated arrival as an eligibility threshold or automatically choose the action.

Test whether this adds a distinct, understandable choice while preserving the existing service contract: before opening there is no meal order, preparation demand, seat/table claim, portion, or food effect. At opening, the person receives an ordinary decision and may choose to eat. If they then wait for a seat, that remains the existing post-opening uncertain seat queue and patience/timeout path.

This is a JIT for a later implementation and evidence slice, not approval to implement. It does not change the Stage 5 roadmap, feature map, ADRs, or the 27-condition/three-repeat choice study design.

## Current source and design baseline

Refreshed against `main@ed429d4f28d31a68be778be5c29865d3662eac4b`. Since the prior `7866963b` snapshot, PR #191 added the stage-first roadmap dashboard and reconciled the Stage 3 03d disposition; it changed no simulation runtime. PR #194 remains the merged Stage 3 notice projection at `6cb9da65`, which does not deliver meal schedules. The roadmap's Stage 5 comparison still treats 60/30/15 minutes as candidate leads, varied separately from patience and cue strength; this JIT preserves the user's decision-time rule.

- `docs/v2/meal-service-design.md` (schedule-aware waiting section and durable meal-order lifecycle) and `docs/v2/roadmap.md` Stage 5 specify guest schedule knowledge as a scenario assumption, a voluntary choice, no pre-opening order/seat/portion, and a separate post-opening seat queue.
- `docs/decisions/0043-per-run-schedules-and-observation-windows.md` makes the resolved meal schedule run-owned and stable for the run.
- `world/rules.py::build_options` currently offers guest `eat` only when `meal_window_at(simulation_time, meal_windows)` returns an open window; the meal target must be the guest restaurant. The surrounding location loop already filters for known, reachable, and role-accessible locations. There is no pre-service wait option today.
- `world/codex.py::DecisionOption` carries an activity, target, service window/location and duration, but no opening time or route-estimate field. `meal_window_at` implements the current half-open interval.
- `world/services.py::_snapshot` supplies run schedule and active activities to engine/rule evaluation. Frozen decisions are applied in the service decision-application path; selected routed activities resolve a route with `route_between`, reject a now-unreachable target, then persist the route and its per-leg seconds on `Activity`.
- `world/engine.py` advances route legs from the persisted route. In the eating activity path, the restaurant order event and meal request are created only when the activity reaches the meal service location. Seat/table admission and meal service are separate existing mechanics; meal-window close interrupts only uncommitted eaters. Preserve this path and its ordering.
- `world/codex.py` describes `reachable_location` separately from known location and permission. Route duration is available as the sum of `seconds` over route legs; it is a modeled path estimate, not observed personal evidence.
- Stage 3's knowledge/communication work is outside this worktree. PR #194 (`codex/stage3-notice-belief-projection`, head `8fc778067dc57472ef907f5589bf639e537b8ed7`) merged as `main@6cb9da653e82504227cb91a3e1c3c55a845a5fa3`; it adds a typed owner-scoped notice-interpretation projection and keeps existing option identities/reasons unchanged. It does not establish delivery or personal belief about meal schedules. Stage 5's checked-in-guest schedule knowledge remains a scenario assumption, not evidence of implemented schedule delivery. This slice must not claim otherwise or alter Stage 3's owner-specific evidence contract. Stage 3 owner closeout and confirmation of the current packet seam remain required before implementation.

## Proposed contract for the later implementation

### Eligibility and choice packet

1. Consider only a guest at a decision boundary with the existing meal intention/pressure sufficient for a meal choice under current rules. Do not add a mandatory choice or a new engine-selected action.
2. Use the run's persisted next guest meal opening and the approved scenario assumption that checked-in guests know the schedule. Offer a typed pre-service travel/wait option only when the restaurant is known, currently reachable, permitted for the guest, and the next opening is in the future and no farther away than the configured lead from the current decision time. Apply the agreed lead to decision time, not route ETA.
3. Include the opening time and, if a current route exists and all its legs have modeled durations, the sum of route-leg seconds as an explicitly estimated travel duration. Do not label it as observed, guaranteed, or personally learned. If route feasibility is known but route-duration data is unavailable, omit the estimate and keep the option if the implementation can still execute the route. If the route itself is absent, do not offer the option. The estimate never suppresses the option, changes the horizon test, starts travel, or determines arrival eligibility.
4. Keep the 60/30/15-minute values as experimental lead conditions rather than hard-coded universal preferences. Existing patience and cue-strength factors can inform choice, but patience must not become an engine timeout or force a selection. Do not change System One choice mechanics in this implementation JIT.
5. A frozen option must be revalidated at application: same run schedule/opening, guest role, known target, current route/access, and still-before-opening lead. If stale, reject/refresh through the existing decision retry path; never silently apply a now-invalid route or create service demand.

### Activity and service lifecycle

1. Selecting the option creates one durable, owner-linked activity that travels to the restaurant and then waits for the selected known opening. Persist the selected opening/window and route in typed activity state or equivalent durable data; retries/restarts must not duplicate the activity or its events.
2. Before service opens, this activity creates no `MealRequest`, `MealPreparation`, meal-preparation task, restaurant seat/table claim, `ORDER_PLACED` event, portion, meal completion, or hunger/satiety effect. It must not reserve kitchen or dining capacity.
3. If the person arrives before opening, they remain in the distinct pre-service wait until the scheduled opening. If route arrival is at or after opening, route completion ends the pre-service wait immediately. At the opening boundary, deterministic event ordering must end the wait before a new decision is frozen, while still requiring a voluntary ordinary meal decision. No automatic order or eating action occurs. If the guest departs or is interrupted before opening, close this activity with a source-supported outcome, clear its pending opening wake, and create no meal demand.
4. At opening, make a fresh ordinary decision available to the owner. Normal `eat` eligibility and application then apply. The normal existing service path must atomically enforce its current order/seat rules. Any post-opening seat wait uses the existing meal-seat wait option and uncertain timeout; it is not represented as a continuation of the known pre-service wait.
5. If the person does not act until the known service window has closed, do not create an order. Record a typed, owner-visible failure/cancellation reason only if supported by an event the person could experience; otherwise end the activity without asserting an unobserved cause. Schedule immutability under ADR-0043 means an in-run schedule change is not currently a supported interruption. A later feature that mutates schedule must revalidate/cancel explicitly.
6. Use deterministic event sequencing and run-scoped idempotency for activity start, route arrival, wait end/opening, interruption, and failure. Preserve causal links from frozen decision through activity and observable events. A replay must not produce duplicate openings, decisions, orders, or seat claims. Do not add blanket wakeups: only the activity owner is reconsidered when their own route/wait lifecycle ends or an existing justified interruption occurs.

## Implementation sequence and dependency gate

1. Re-read current `main`, Stage 1 service/seat/order integration, Stage 3 knowledge/packet integration, and this JIT before source work. Do not use or inspect preserved Stage 1 Run2 or any other session's DB/API.
2. Wait until Stage 1's active dinner/service slice has a merged, reviewed service contract and its owner reports the slice closed. At this refresh, main still says actual same-dinner shared-party evidence is pending. PR #192 merged the cook-start boundary characterization JIT at `7af0045e28e5ddcbec72ea2198734cdbab62cdee`; the current roadmap work-slice register says its source implementation is active and separately assigned, but no next-boundary behavior or dinner-study result is established. Neither that plan merge nor the pending study closes this gate. The clearing event is the exact Stage 1 merge SHA plus a refreshed source audit confirming its seat/order/close/release path and owner closeout.
3. PR #194 has merged at `6cb9da653e82504227cb91a3e1c3c55a845a5fa3`; before implementation, obtain Stage 3 owner confirmation of the current packet seam and refresh the audit against the exact merged interface. The merged projection does not implement meal-schedule delivery. Keep Stage 5's schedule-known scenario assumption distinct from source-linked personal belief; do not implement schedule delivery in this slice.
4. Obtain a fresh exact-main JIT review after both dependency events, resolve any interface overlap, then implement in a new short-lived branch. Do not edit Stage 1/3 branches or modify their roadmap rows.

## Falsifiable validation for the later implementation

Use focused isolated service/rule/engine tests with explicit frozen state and a real scheduled boundary. The tests must fail for the described broken behavior, not merely mirror current code shape.

- **Positive early choice:** At decision time `open - lead`, a hungry eligible guest who knows/reaches the restaurant receives a voluntary typed wait/travel option with the opening and route estimate. A guest outside the lead does not receive it. Vary route duration while holding decision-to-open lead fixed; eligibility must not change. This proves the engine uses decision time, not ETA.
- **Unknown estimate:** A feasible route without duration information still gives an option with no estimate; it must not fabricate zero or block choice. An unreachable target gives no option and application fails closed if a frozen route becomes unreachable.
- **No premature demand:** Apply the wait option, advance through route arrival to just before opening, and assert no order/request/preparation/table claim/food effect exists. Restore a test-only mutation that places an order at arrival; the negative assertion must fail specifically because it observes that premature request/event/claim.
- **Opening remains voluntary:** At the opening boundary, close only the known wait and freeze a normal decision. Assert there is no order until that owner selects ordinary `eat`. A mutation that automatically creates an order or forces `eat` at opening must fail.
- **Separate seat wait:** Make a seat unavailable after opening. Confirm only then that existing seat-wait/patience semantics apply, independently of the pre-service wait duration.
- **Interruption and close:** Interrupt or cancel before opening and assert activity/wake closes idempotently with no demand. Let the opening be missed until after service close and assert no order is created. Cover same-time arrival/open tie ordering and replay/retry to prove no duplicate lifecycle events or decisions.
- **Causality and information scope:** The selected opening and route estimate appear only in the owner's frozen choice context/activity; do not expose another guest's private belief or infer arrival from estimate. Attribute the schedule fact to the scenario assumption, not a fabricated conversation or personal observation.

Before a later test plan is frozen, inspect the actual activity status and interruption enums to choose valid typed outcomes. If the current engine cannot suspend at a known opening without broad wakeups or falsely claiming a personal observation, stop and split that underlying lifecycle capability into a prerequisite JIT rather than weakening the invariants.

## Evidence boundary

This plan is based on committed source/design at the stated base and the resolved timing decision dated 2026-12-14. It does not claim Stage 1's preserved Run2 validates meal waiting, and it makes no claim that schedule delivery to guests is implemented. No source, test, runtime, database, API, provider, roadmap, feature-map, or ADR changes are part of this goal.
