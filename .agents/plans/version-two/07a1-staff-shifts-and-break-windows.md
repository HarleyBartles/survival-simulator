# Stage 7a.1: Staff shifts and break windows

Status: Complete in implementation PR #72, merged at `a986ef96bd2ab820712e44ecd2302d973a04c3c5` after exact-head review. Review fixes keep the staff schedule constraint non-null, ground the bootstrap briefing in staff arrival, align initial task actors with the shift roster, keep report route length out of supervisor criteria, and wake free pressured staff at break opening only when the break creates a feasible staff-space activity. The bootstrap carries the overnight team into midnight, completes pre-handoff activities before 06:00, records all same-time shift endings before starts, sends the team off-site, and returns it because the storm begins at 16:00. Wet exposure is caused by the persisted storm event while retaining the person's preceding off-site presence event as separate provenance. Carried-in overnight staff do not receive sleep recovery while already on duty. Provider selection and live meal service remain subsequent JIT slices.

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to complete this plan task by task.

**Goal:** Model a two-shift hotel rota and voluntary, person-specific break windows so staff work options and personal choices follow their own schedule.

**Architecture:** Store one typed shift assignment with each staff profile and derive on-duty and break-window status from authoritative simulation time. The engine records shift transitions and offers ordinary pressure-backed activities during a person's break window; it does not force a break or add a generic `take a break` choice. This first slice establishes schedule and eligibility mechanics; a later service slice will connect guest and staff meal requests to cooked servings and finite cook capacity.

**Tech Stack:** Django, MySQL, Pydantic catalog models, SimPy event boundaries, React person inspection.

**Spec:** [Version-two roadmap, Stages 7a and cutover gate](../../../docs/v2/roadmap.md); [simulation invariants](../../../docs/v2/simulation-invariants.md); [feature map](../../../docs/v2/feature-map.md); [ADR-0011](../../../docs/decisions/0011-location-offerings-as-data.md), [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md), and [ADR-0022](../../../docs/decisions/0022-record-engine-owned-activity-outcomes.md).

**Execution Strategy:** `executing-plans` - this is one tightly coupled schedule/schema/bootstrap/engine/decision/UI slice. Keeping one implementation context is useful because shift identity, logical-time boundaries and owner-only Jev context must agree; independent task agents would add contract handoffs without useful parallelism.

## Global Constraints

- Staff shifts are fixed scenario rules, not randomness: day shift is 06:00-18:00, overnight shift is 18:00-06:00.
- The roster is split to cover each service window: day shift has the manager, receptionist 1, housekeeper, security officer 1, head chef and cooks 1-2; overnight shift has receptionist 2, security officer 2 and cooks 3-4.
- Every roster assignment has one persisted schedule code. Its typed definition owns both the recurring shift and the one-hour break opportunity, so replay and inspection do not reconstruct break times from role or current time.
- The regular guest meal windows are breakfast 07:00-10:00, lunch 12:00-14:00 and dinner 18:00-20:00. This plan does not implement guest meal service or cooked servings.
- Breaks are optional time windows. They do not interrupt active work, force an activity, create an intention or wake an unpressured person.
- A break opportunity exposes only activities already justified by the person's pressures and known, reachable staff-room offerings. Guests and on-duty staff do not gain generic `wait`, `safety`, `hide`, or unsupported meal choices.
- A staff member's Jev packet contains that person's own schedule only. It does not expose coworkers' live shift, location, task, needs, activity or private knowledge.
- Shift and break transitions are scheduled simulation work. Wall time, DB time, provider latency and polling do not advance the schedule.
- A staff task is claimable only by a role-eligible staff member who is on shift and can finish its declared travel plus service duration no later than shift end. Existing owned work is not forcibly interrupted at a shift or break boundary and may finish afterward.
- Keep current SimPy mechanics, shared task ownership and scenario geometry. No general inventory, room service, economy, communications network, second shift engine, or recurring per-second poll is introduced.
- One canonical typed catalog owns shift and break meanings. Keep bootstrap ruleset and Jev contract identity single-sourced; bump each only if its consumed contract actually changes.

## Review Focus

- Exact 06:00 and 18:00 transitions, including a run that starts at 18:00, must emit each transition once and select the correct roster without a zero-time loop. Cover in Tasks 1 and 3.
- A break opening must not wake an unpressured employee or unrelated people, and an employee already executing work must continue it. Cover in Tasks 3 and 4.
- Staff must not receive restaurant eating choices or staff task claims while off shift; stale frozen choices at a shift boundary must fail safely. Cover in Task 4.
- Bootstrap must leave all staff inside at 18:00, preserve seeded personal variation, and record a pre-shift meal before both day and overnight shifts without Jev. Cover in Task 2.
- Bootstrap begins with overnight staff already on duty in the hotel, completes any ongoing bootstrap activity before the 06:00 handoff, records all shift endings before same-time starts, and returns the team wet in response to the 16:00 storm so they can reach their post by 18:00. Day staff remain through their 18:00 handoff because the storm prevents departure. Guest overnight stays, meal routines, outings and arrivals remain seeded and causal. Cover in Task 2.
- Two cooks must not have overlapping scheduled break windows during either service window; validate actual coverage from the typed roster in Task 1.

## Accepted first-slice rules

- Shift and roster assignment:
  - **Day 06:00-18:00:** `staff-manager`, `staff-reception`, `staff-housekeeping`, `staff-security-1`, `staff-head-chef`, `staff-cook-1`, `staff-cook-2`.
  - **Overnight 18:00-06:00:** `staff-reception-2`, `staff-security-2`, `staff-cook-3`, `staff-cook-4`.
- Assign a stable schedule code in the canonical roster and persist it on each staff person. Catalog definitions specify the shift and break interval. Initial break slots are: day manager 13:00-14:00; receptionist 1 10:00-11:00; housekeeper 14:00-15:00; security 1 15:00-16:00; head chef 11:00-12:00; cook 1 10:00-11:00; cook 2 14:00-15:00; overnight receptionist 00:00-01:00; security 2 02:00-03:00; cook 3 20:00-21:00; cook 4 21:00-22:00. No cook break overlaps a meal-service window or another cook's break. A window is an availability interval, not a required break.
- Existing guests' seed/history variation remains seed-driven. The assigned shift and role coverage are fixed by the hotel scenario; the bootstrap's pre-shift choices, off-site interval and personal history remain generated from each person's needs and seeded randomness.
- During an on-shift break window, a free employee may choose among their normal, pressure-backed staff-area activities. Outside the window, those same activities remain available to an off-shift employee. This plan does not add food to staff-room offerings or live staff meal service; a later service stage supplies live meals as part of the demand-driven meal-service model. Bootstrap-only pre-shift meals are historical activities and do not claim live kitchen service.
- Work already in progress continues through its chosen duration. New tasks and offers are unavailable off shift. Do not represent a shift change as an activity interruption or task failure.

## Task 1: Define canonical rota and persist staff assignment

**Files:**
- Modify: `world/codex.py`
- Modify: `world/models.py`
- Modify: `world/scenario.py`
- Create: `world/migrations/<next>_staff_shift_assignment.py`
- Test: `world/test_staff_identity.py`, `world/test_rules.py`

- [x] Add typed day/overnight shift names and validated definitions with start/end seconds and semantics. Add typed break-window definitions and assign one slot per staff member in the single canonical `STAFF_ROSTER` data structure.
- [x] Add nullable `Person.staff_schedule_code`; its typed catalog definition contains shift code and break interval. Enforce guests have no schedule and staff have a valid schedule. Extend roster validation so every staff member has exactly one valid schedule and the expected 7/4 day/overnight coverage.
- [x] Add a data migration that assigns existing staff rows by stable roster code before the role/schedule constraint is installed. New run creation must always assign a schedule; no application fallback should guess a missing code.
- [x] Add a migration/API test proving a guest cannot carry a staff schedule, a staff member cannot have a null or unknown schedule, and the fixed role split covers breakfast, lunch and dinner with at least one cook on duty.
- [x] Before declaring the constraints complete, temporarily remove the schedule-validation condition and show the negative case accepts an invalid assignment; restore it and show the test fails for that reason.

## Task 2: Align seeded bootstrap with the rota

**Files:**
- Modify: `world/bootstrap.py`
- Modify: `world/codex.py`
- Modify: `world/scenario_contract.py`
- Modify: `world/scenario.py`
- Test: `world/test_bootstrap.py`

- [x] Make the no-Jev staff bootstrap use the assigned schedule and a per-schedule arrival/meal window. Day staff arrive at the hotel by 04:00, eat in the staff room from 04:00-05:00 and reach their post by 06:00. At midnight the overnight roster is already at work; it hands over at 06:00 and leaves the hotel before returning for storm shelter. These are bootstrap-only historical routines, separate from guest meal service.
- [x] Use deterministic per-person random streams and pressure-aware, seeded meal/skip choices; preserve the fixed storm at 16:00, required 18:00 hotel occupancy and seeded variation in meals, arrival, wetness and history. The manager briefing is recorded only after all staff have arrived, so its recipient list matches actual delivery.
- [x] Ensure the overnight crew's carried-in 00:00-06:00 work, off-site arrival, storm return and pressure-backed pre-shift meal choice are recorded before its 18:00 shift start. Ongoing bootstrap activities must complete before 06:00; a centralized transition phase records all shift ends before any starts at the same time. Do not grant already-on-duty overnight staff sleep recovery. Day staff remain inside through the 18:00 shift end because the storm prevents departure. Bootstrap activity and shift events are ordered and causally linked.
- [x] Keep the storm as the primary causal parent of each rain exposure while preserving the prior off-site presence event as distinct payload provenance. Record prior hydration at the overnight worker's assigned post, and suppress hydration whose service duration would cross the 06:00 shift handoff. Prove the cutoff with the real 100-person, seed-12 hotel: forced thirst yields a first drink at 01:48:51 and a second threshold at 05:59:51; removing the duration guard must produce the failing 06:00:51 completion.
- [x] Bump the bootstrap ruleset identity once at its source when the persisted bootstrap contract changes. Do not duplicate version strings in tests, API code or documentation.
- [x] Prove same seed produces the same staff schedules and bootstrap timeline, distinct seeds vary personal meal/arrival/history choices, and all tested populations reach 18:00 with every person inside. Cover midnight carried-in duty, the 06:00 departure/handoff, 16:00 storm exposure and 18:00 cutover.

## Task 3: Schedule live shift and break boundaries

**Files:**
- Modify: `world/engine.py`
- Modify: `world/services.py`
- Modify: `world/codex.py`
- Test: `world/test_engine.py`, `world/test_services.py`

- [x] Include each staff member's next shift or break transition in the engine's next-boundary calculation. At a shared timestamp, use these domain phases: advance continuous pressures and finish already-running activities; apply task/offer completions, expiries and deferred-work deadlines; apply all shift and break transitions; publish newly available work whose due time is this boundary; then freeze one decision snapshot and queue only affected people. Within each phase, use stable person code then task ID ordering. This makes the 18:00 kitchen task available to the new overnight roster and makes 06:00 coverage change before new task claims; no decision sees a partially switched roster.
- [x] Derive duty from persisted typed schedule and logical time, including day rollover. At break open/close, update only the affected staff member's availability. Do not persist one row per second or poll every worker.
- [x] Deduplicate transition events and decision wakeups when a shift change, task event and pressure threshold occur at the same time. If the run begins at a transition, establish the correct current status without replaying a past transition.
- [x] Test multiple same-time transitions, overnight day rollover, start-at-18:00 behavior, replay from the serialized schedule, and a negative run with no staff/time transition due. Demonstrate each new negative test fails for its own intended reason.

## Task 4: Ground task and break choices in each person's schedule

**Files:**
- Modify: `world/codex.py`
- Modify: `world/bootstrap.py`
- Modify: `world/engine.py`
- Modify: `world/rules.py`
- Modify: `world/decision.py`
- Modify: `world/services.py`
- Modify: `world/scenario.py`
- Test: `world/test_rules.py`, `world/test_decision.py`, `world/test_staff_offers.py`, `world/test_services.py`

- [x] Derive `on_shift`, `off_shift`, `break_available` and remaining shift time through one typed codex function shared by bootstrap, engine and live packet construction; include only the decision owner's schedule in Jev packets and keep coworker schedule details private. Bump the centralized Jev contract version because the packet shape changes.
- [x] Suppress new staff-task claim/resume and supervisor-offer choices unless the worker is on shift and shortest feasible travel time to the task plus remaining declared service duration is no greater than remaining shift time. Apply this to task discovery, supervisor recipient choices, offer acceptance and frozen/stale-choice application. Keep recipient route length private from the supervisor's decision criterion; the worker's route remains an engine feasibility check, while the offer's duration is the declared service duration. Record a rejected stale choice as an explicit conflict without changing ownership. Existing work is allowed to finish beyond shift end.
- [x] Gate on-shift staff-room leisure/rest choices behind an open break window and the existing pressure/knowledge/access/reachability checks. Keep staff water availability at its existing plausible tap locations and do not add eating to the restaurant or staff room in this slice.
- [x] If a staff member is actively working at break opening, do not interrupt or wake them for the break; if work completes during the window, allow the ordinary completion decision to include currently feasible break activities. Off-shift people may still pursue normal staff-area needs.
- [x] Add exact packet and application tests for high pressure during a break, low pressure during a break, no pressure at break open, off-shift duties, a task that cannot finish because travel plus service exceeds remaining shift time, a stale task choice after shift end, and private coworker schedule exclusion. Verify choices are from the frozen option list.

## Task 5: Show staff schedule in inspection and validate the full slice

**Files:**
- Modify: `world/services.py`
- Modify: `frontend/src/App.jsx`
- Modify: `frontend/src/index.css` (the current global UI stylesheet; `App.css` does not exist)
- Test: `world/test_api.py`

- [x] At the run's current simulation time, project each staff member's catalog-derived shift label, duty state, remaining shift seconds, break availability, and next/current break window into operator-facing person details and run detail. Keep this separate from the static job profile and do not add a roster or coworker schedule to any decision packet.
- [x] In the selected-person panel, show job, shift label, current duty state and next break window in plain language. Keep the existing dot/ring role and activity semantics unchanged.
- [x] Add API assertions that a person's assigned shift and break schedule are visible to the operator, absent from guest decision context, correct at 05:59:59/06:00/17:59:59/18:00, and that a break window is shown as open during the window. Verify the overnight staff member's post-midnight break is projected to the next day when appropriate.
- [x] Run focused backend tests for catalog, migration, bootstrap, engine boundary, decision privacy and API projection; run frontend lint/build and `git diff --check`. Do not run the optional 100-person overnight test in the regular test path.
- [x] The three seeded 100-person scripted runs previously recorded here covered dinner, overnight transition and breakfast, reaching 15h27m-16h07m elapsed from the 18:00 start; they used the pre-v10 bootstrap and are historical evidence, not validation of this shift-aligned startup. Focused seeded bootstrap tests now cover exact 06:00 and 18:00 handoffs, storm-caused overnight return, pressure-driven meal/skip choices, overnight hydration cutoff, and reproducibility/variation. Save raw outputs only to scratch, not Git.
- [x] Keep sustained runtime validation finite and stage-appropriate: do not repeat short capped runs before local System One is integrated. The roadmap's 8b cutover gate now requires a separately measured scripted run and a real local-System-One run with enough wall time to reach the full-day/overnight target, monitoring progress, provider fallback, storage and representative behavior.
- [x] Refresh the feature map and roadmap with exact evidence, obtain an independent exact-head Luna review, resolve findings, merge PR #72 at `a986ef96bd2ab820712e44ecd2302d973a04c3c5`, and fast-forward `codex/version-2-simpy` before planning the next roadmap slice. The full-day multi-seed cutover criterion remains at Stage 8b, where it will be run on the cutover candidate rather than inferred from these capped diagnostics.

## Exit conditions

Stage 7a.1 implementation closes when typed, persisted shift assignments and voluntary break windows behave correctly at exact boundaries; bootstrap and 18:00 state honor the schedule while retaining seed variation; off-duty work and unsupported break choices are suppressed in both packet generation and outcome application; a selected person can inspect their own shift; and the focused boundary, privacy, bootstrap, recovery and replay checks pass. The three prior 100-person scripted runs reached 15h27m-16h07m elapsed under the pre-v10 bootstrap and are retained as historical performance evidence only. Full-day, multi-seed calm-hotel acceptance and refreshed sustained performance evidence belong at Stage 8b after local System One integration, where the runs must be allowed enough wall time to reach their target. This slice does not claim working guest meal demand, cooked portion inventory, cook-throughput waits, live staff meal fulfillment or reception queues; those remain later roadmap work.
