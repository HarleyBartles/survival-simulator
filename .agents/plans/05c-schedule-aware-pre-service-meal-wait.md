# Stage 5 JIT: Schedule-aware pre-service meal waiting

Status: implementation in progress for Session 2. This JIT is pinned to `main@c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231`. Independent exact-plan review passed against this base before source edits. The reviewed plan checksum and review evidence are retained in the Session 2 handoff; refresh the plan and review after any material contract change.

## Authority and bounded goal

The Session Manager assigned this slice on 2026-12-17 and approved the following boundaries: a checked-in guest may know meal times from reception; compare 60, 30 and 15-minute opening leads against patience and decision-cue strength separately; do not create meal demand before opening; end a selected known wait at opening; keep the later seat queue and its timeout separate. Stage 1 evidence is optional input to later calibration, not an implementation gate. This goal permits code, tests, plan/design/ADR/roadmap alignment, and a PR through green hosted checks. It excludes live simulation runs, local or hosted provider/model calls, and shared simulation resources.

Add one voluntary guest action that travels to the restaurant for a known upcoming meal opening and, if the guest arrives early, waits until that opening. The engine must not choose this action, convert it to an order, claim a seat, create preparation demand, serve food, or relieve hunger. At opening, complete the wait and offer a fresh ordinary decision. A guest must select the existing `eat` action after opening before the normal seat/order path can begin.

The run-owned look-ahead setting is proposed as `pre_service_meal_wait_lead_seconds`, with supported test settings 900, 1,800 and 3,600 seconds and a default of 3,600. It belongs in the existing persisted `RunSchedule` JSON, not a process-global constant. These values are study conditions, not calibrated preferences. The opening lead is measured from decision time. The route estimate is informational and must not alter eligibility.

The old 05c design proposed 81 external decision requests to compare lead time, patience and cue phrasing. This assignment forbids provider/model calls. This implementation must therefore use deterministic tests and make no claim about actual D1 choice sensitivity. Preserve the existing D1 choice path; do not create cue variants or call providers/models in this goal. Record the requested lead-time versus patience/cue-strength comparison as empirical follow-up requiring a separately reviewed, authorized run plan.

## Current main evidence

- The exact base is `c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231`; the new worktree is `codex/stage5-pre-service-meal-wait-impl` at that commit.
- `Run.schedule` is persisted JSON. `world/run_schedule.py::RunSchedule` currently owns meal windows and staff breaks; `resolve_run_schedule` rejects other sections. Extending this validated run-owned value keeps the lead reproducible without a new Run column.
- `world/codex.py::meal_service_windows_for` exposes the run meal windows in guest packets. The initial knowledge claim is the existing scenario-level check-in assumption, not an observation, Evidence row, or personal communication event. Reception delivery remains out of scope.
- `world/rules.py::build_options` offers guest `eat` only when `meal_window_at` says service is open. Its location loop already restricts candidates to locations the person knows, can reach, access and use. `freeze_decisions` passes reachable location codes, while `world/services.py::route_between` returns the shortest route, `[]` when already there, and `None` when unreachable.
- A generic `DecisionOption.estimated_duration_seconds` is the selected activity duration. It must not carry route ETA. `world/codex.py::DecisionOption` is part of contract v40; supported historical packet versions are 36 through 40. New schedule-wait fields/options must be versioned without breaking stored v36-v40 requests.
- `world/services.py::_apply_registered_activity_action` creates a persisted `Activity` and recomputes the current route. `Activity` already stores the route, service window, stage and due boundary. `world/restaurant_seating.py::meal_occurrence_opening_at` derives an occurrence opening from the immutable run schedule, service window and activity start time.
- In `world/engine.py::advance_to_next_boundary`, route legs advance in SimPy and the existing `eat` service path creates the order at restaurant service arrival after seat allocation. The new action needs a distinct activity code so it cannot fall through that `eat` path. An activity with no declared shared resource must not create an implicit capacity-one wait.
- The existing seat wait is owner-specific, begins only after an open-service `eat` decision, and uses the separate `meal_seat_wait_seconds` patience deadline (300 to 1,800 seconds). Do not apply that timeout to a known pre-service wait.
- The current main design labels this behavior a candidate, and the Stage 5 row in `.agents/roadmaps/version-two/roadmap.md` makes the five-arm Stage 1 handoff a gate. The manager-approved assignment removes that dependency and treats Stage 1 evidence as optional input to later calibration.

## Chosen behavior contract

### Eligibility and choice

1. Consider guests only, at an ordinary decision boundary, with hunger at the existing meal-choice threshold and the existing intention/pressure rules. Do not make the option mandatory or add an engine-selected fallback.
2. When a guest is already in an open meal window, retain the existing local or travel-to-`eat` choices. Otherwise, find the next run-scheduled meal opening. Offer the new action only when its opening is in the future and within the run's configured lead from the current decision time, and the guest knows, can access and can currently reach the restaurant.
3. A typed option identifies the selected meal window and absolute simulated opening. It includes a separate route-duration estimate computed from the same graph view used for eligibility. Use zero only for `route_between == []` (already there); do not offer an unreachable target. Never use the route estimate as the lead threshold, activity duration, wait deadline or a reason to suppress an otherwise eligible option.
4. Use a distinct `ActivityName` and typed option for pre-service travel/wait. Preserve hunger as the reason/intention. The description states the opening and route estimate as estimates, in neutral language. The 60/30/15 conditions and patience values are varied independently in tests. Patience affects the person's decision context only; it never expires or shortens the selected wait. Decision-cue wording must not force the option or alter mechanics.
5. At application, revalidate the owner, run schedule/window, role, restaurant access, and route. If the route is no longer possible or the opening is stale, use the existing stale-decision retry path and create no activity or meal demand.

### Activity and service lifecycle

1. Persist one owner-linked activity with its selected service window, route, causal decision, and a deterministic opening derived from the run's immutable schedule. The travel route is mechanical; route ETA remains separate from the opening lead.
2. If the guest is already at the restaurant, wait there until opening. If travel ends before opening, wait at the restaurant until opening. If travel ends exactly at or after opening, complete the wait at arrival and offer a fresh ordinary choice. This prevents an extra wait equal to the travel time.
3. If opening ends the activity, complete it once at that simulated time and reconsider only its owner. Do not auto-select `eat`. If the service window closes before a late traveler reaches the restaurant, terminate the activity using the existing source-linked meal-window close outcome, with no order. Schedule close remains half-open and precedes seat allocation.
4. Until an explicit ordinary `eat` choice is applied after opening, assert no `MealRequest`, `MealPreparation`, kitchen task demand, seat/table claim, order event, portion, served-food event, or hunger/satiety effect. The new activity declares no scarce resource.
5. Once the owner chooses ordinary `eat`, retain the current atomic seat/order path. If no seat is available, only then does the existing uncertain seat wait and patience timeout apply. It is a separate activity phase with its existing reason, deadline and events.
6. Preserve deterministic same-time ordering, transaction rollback, decision retry, restart reconstruction and idempotency. Do not add passive/bystander knowledge, an invented reception conversation, schedule mutation, clock wakeups, room service, or a generic wait framework.

## Implementation work and boundaries

1. Reconcile the Stage 5 roadmap entry with this assignment: remove the Stage 1 dependency and keep its five-arm evidence as later calibration input. Promote the existing meal-service design candidate into the approved bounded contract. Add ADR-0052 for the chosen schedule-aware pre-service wait, amending ADR-0029 for demand/order boundaries, ADR-0031 for the separate seat wait, and ADR-0043 for the run-owned lead setting. Update the ADR index and affected design references in the same change.
2. Extend the run-schedule JSON contract with the validated per-run lead and default/test values. Preserve existing schedule inputs and API validation. No schema table/column is expected; if code inspection finds that the setting cannot be kept run-owned and replayable without schema changes, stop and refresh this JIT before implementation.
3. Bump the decision contract to the next version for the typed option/context addition. Preserve decoding and validation of frozen versions 36-40. Add the new typed action/activity and only the context needed to explain eligibility and estimate. Register the new typed option with `world/rules.py::_build_domain_catalog` as an adapter to its already-registered `activity:pre_service_meal_wait` action; `DomainCatalog` dispatches adapters by exact payload type, so inheriting `DecisionOption` does not make the new subclass reachable from the actual D1 phase composer.
4. Generate the option from the existing owner knowledge, hunger, access and reachability path. Compute the route estimate from the same snapshot. Revalidate at apply time. Keep the actual activity duration schedule-derived and distinct from route ETA; inspect the existing activity-duration contract before choosing the representation.
5. Implement the distinct travel/wait completion at the selected opening and the late-arrival/window-close outcome. Reuse existing event, retry, transaction and replay semantics where they fit. Do not change existing `eat`, seat, meal-preparation or Stage 1 behavior.
6. Update `.agents/roadmaps/version-two/feature-map.md` from source and test evidence, the Stage 5 roadmap disposition, `docs/v2/meal-service-design.md`, and the ADR index/record only as justified by the reviewed design. Refresh this JIT if the reviewed design changes.

Expected implementation boundaries: `world/run_schedule.py`, `world/codex.py`, `world/rules.py` (including the D1 action adapter), `world/services.py`, `world/engine.py`, existing relevant `world/test_*.py` suites, `.agents/roadmaps/version-two/roadmap.md`, `.agents/roadmaps/version-two/feature-map.md`, `docs/v2/meal-service-design.md`, `docs/decisions/0052-schedule-aware-pre-service-meal-wait.md`, and the ADR index. Avoid unrelated Stage 1 rows, provider code and UI work unless source evidence proves a required contract is missing.

## Falsifiable validation

- **Lead boundary:** For each 900/1,800/3,600-second run setting, exercise a guest decision exactly at the configured lead and just outside it. The candidate is present at the boundary and absent outside it. An open window still yields ordinary `eat`; a disabled/zero lead yields no pre-service candidate.
- **Decision time, route estimate and null route:** Use a unique known path. Change one edge duration while preserving reachability. The route estimate changes, but lead eligibility and option identity do not. A guest already at the restaurant receives estimate zero. A `None` route produces no option and a stale route at apply creates no activity.
- **Patience and empirical cue follow-up:** Use fixed persisted wait choices for patience 0, 0.5 and 1. Each selected wait reaches the scheduled opening with no patience-expiry event. Do not fake D1 answers to claim cue or preference effects. Preserve the existing choice path. Evaluate lead-time versus patience/cue sensitivity only under the separately reviewed, authorized empirical follow-up; no provider/model call is part of this slice.
- **No premature demand:** Apply the selected wait and advance through travel to just before opening. Assert no request, order, seat/table claim, preparation, portion, served-food event or hunger effect exists. Temporarily mutate the route-arrival path to create an order and require this negative assertion to fail on that order/event; restore the code and pass the test.
- **Opening remains voluntary:** Advance to opening. The wait completes once and only its owner is reconsidered. Assert that no order exists until the owner selects ordinary `eat`. A mutation that creates an order or chooses `eat` at opening must fail at the order/selection assertion.
- **Travel/open/close ties:** Cover already-at-restaurant, arrival before opening, exactly at opening, after opening and after close. A late arrival during an open window receives a fresh choice immediately; after close no order is created. Cover half-open close ordering and retry/reconstruction without duplicate activity or events.
- **Seat wait remains separate:** After opening, choose `eat` with the seat unavailable. Assert the established seat-wait reason and deadline derived from patience, and confirm that this deadline did not apply to the pre-service wait.
- **Historical packets:** Validate representative stored v36-v40 packet fixtures after the v41 addition. Migration autodetection must report no database migration unless source review identifies an actual schema requirement.

Use existing focused rule/contract/engine/service/API tests, then full Django `--parallel 4` before PR. Read the local simulation operations skill and schema/run lifecycle runbook before test setup. Use an owner-isolated helper only when needed, record exact identity/deadline before any DB query, run a single sequential test command, and close/verify only the exact helper. No live simulation, provider/model call, preserved Stage1 run, or peer resource is in scope.

## Review and handoff gates

- Obtain an independent exact-plan review of this JIT against `main@c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231` before source edits.
- After implementation, refresh the feature map and JIT, run focused and full tests, mutation proof, migration/system/static checks, and diff checks.
- Obtain a fresh independent review of the exact final PR diff; resolve findings and repeat review until green.
- Publish one finalized draft PR to `main`. Own hosted Django and Frontend checks on the exact head through green review/check handoff. Do not merge or mark ready; serialized integration is manager-owned.

## Evidence boundary

The current plan state is based on tracked source and documents at `main@c5f091e26bb6ec27b7f6ccb1a52c94e11e59b231`, including the current v40 decision packet, immutable per-run meal schedules, demand-backed order/seat mechanics, and owner-specific seat patience. The Stage 1 five-arm closeout is not evidence required to implement this mechanic. No actual meal-wait preference, cue sensitivity, population calibration, provider behavior, live run outcome, or Stage 1 acceptance is claimed by this code slice.
