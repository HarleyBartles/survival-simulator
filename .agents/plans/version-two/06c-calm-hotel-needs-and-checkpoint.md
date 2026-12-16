# Stage 6c: Calm-hotel needs and behavior checkpoint Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the artificial 18:00 hunger/thirst wave by deriving bootstrap needs from seeded meal histories, giving people quick local access to plentiful water, and verifying a believable calm-hotel run before Stage 6d.

**Architecture:** Keep bootstrap as a fast, seeded, no-Jev SimPy lead-up that records why and when each meal happened, then derives pressure with the existing shared rates. Model ordinary water as a typed, local-only activity offered by hotel locations; the lounge's social alcoholic drink is a separate future offering and must not satisfy thirst. Do not add live meal queues, service windows, staff shift/break enforcement, room service or inventory in this stage.

**Tech Stack:** Django, MySQL, React, SimPy, Pydantic codex, existing Jev adapter.

**Spec:** [Version-two roadmap, Stage 6c](../../roadmaps/version-two/roadmap.md); [simulation invariants](../../../docs/v2/simulation-invariants.md); [feature map](../../roadmaps/version-two/feature-map.md).

**Execution Strategy:** `executing-plans` - bootstrap and catalog changes are tightly coupled through activity eligibility, state derivation and run setup; an inline executor can keep these semantics aligned and use one integrated evidence sequence. The nearest alternative, subagent-driven development, would add handoff cost without independently releasable code tracks.

## Global Constraints

- The engine determines feasible options and effects; seeded bootstrap rules choose without Jev.
- Hunger and thirst are normalized pressures whose values are derived from recorded events and the canonical growth/effect rules.
- Fixed storm start remains Day 1 16:00 and live simulation starts Day 1 18:00.
- Per-person bootstrap randomness remains isolated from display names and other people's random streams.
- A local water option must not require travel or queue behind a shared drink-service capacity.
- Room service, live meal service windows, staff shifts and breaks, and lounge alcohol effects remain future work.

## Review Focus

- **Meal history and pressure disagree:** a recorded breakfast/lunch or pre-shift meal must determine the derived hunger at 18:00; a negative test removes/changes that meal record and proves hunger changes for the causal reason.
- **People eat outside windows or at impossible times:** guest bootstrap meal events must occur only in the declared breakfast/lunch windows, and each staff meal must be after waking and before that person's scheduled shift.
- **Hydration turns into another queue:** local water must only appear for the current location, must not be capacity-limited, and the lounge's social drink must not be offered as thirst relief.
- **Variation is fabricated to hit a target:** fixed seeds replay exactly; other seeds vary meal times and omissions while fixed storm/handoff facts remain stable. Do not require every guest to eat in every window or impose a target hunger percentile.
- **Checkpoint hides weak live behavior:** report scripted bootstrap evidence separately from a bounded real-Jev sample, and inspect persisted activity/housekeeping causality in the UI.

---

## JIT baseline at `d15f90a`

- `world/bootstrap.py::_initial_history` currently records one prior-evening meal and drink, then derives needs from time since those events. Day 1 breakfast/lunch and staff pre-shift meals are absent. `staff_process` selects a 09:00-15:30 shift arrival but does no pre-shift meal routine.
- The seeded guest routine uses the typed `build_options` catalog, isolated per-person random streams and SimPy movement/activity time. Bootstrap ends at 18:00 after storm exposure at 16:00; it does not call Jev.
- `world/codex.py` defines `drink` as a five-minute thirst activity with `obtain_drink`; `world/scenario.py` offers it only in the two-person-capacity lounge. Other activities are derived from location offerings and pressure thresholds.
- `world/rules.py::build_options` generates remote choices for every reachable offering; an explicit local-only activity property is needed so water cannot cause travel to another tap.
- Activity codes appear in saved choices/events, API projections and tests. The Jev contract is centrally versioned at `CONTRACT_VERSION = 12`; bootstrap semantics are centrally identified by `BOOTSTRAP_RULESET_ID = "storm-hotel-bootstrap-v5"`. Old local runs are disposable and may be cleared through the named runbook command after authorization already granted.
- Run 8 (seed 390327719), sampled at 18:02:24, had all 11 staff at hunger 1.0 and thirst 1.0; guest mean hunger was 0.55 with 62/89 at the 0.30 offer threshold (25 near 1.0); guest mean thirst was 0.51 with 59/89 at the 0.25 threshold (24 near 1.0). A guest at hunger 0.219 and thirst 0.263 had `obtain_drink` active and was travelling to the lounge. This independently corroborates Run 7's 18:00 need mismatch; it remains one additional seed and a short live interval.
- Accepted ADR-0011 makes location offerings scenario data; ADR-0018 makes the activity catalog the typed source. Extend those semantics without introducing a generic inventory or a role-specific duty script.

## Settled behavior for this slice

- Guest hotel meal windows for the bootstrap are breakfast 07:00-10:00 and lunch 12:00-14:00. Dinner starts at 18:00 and belongs to live Stage 7a, not the lead-up. A meal is a seeded, pressure-grounded personal routine outcome; not every guest must eat in both windows. Preserve honest omissions and long gaps.
- A same-day arrival or a guest already out during a window may have an offsite meal event if their seeded routine/need supports it. Hotel restaurant meals must be recorded at the restaurant; do not claim room service. Do not teleport a person for a meal or make an out-of-hotel person aware of hotel service.
- Each staff member gets a generated pre-shift meal after waking and before their own generated shift start, in a feasible breakfast/lunch window. The meal is a bootstrap history event, not a new live staff privilege or automatic work interruption.
- Derive 18:00 pressure using the existing `integrate_pressure` and canonical hunger/thirst rates from each person's latest relevant event. Ordinary water consumed with a recorded meal is a distinct hydration fact; it must not turn lounge alcohol into water. Never assign a shared starting pressure or tune toward a target percentage.
- Replace the thirst-driven lounge `drink` with typed `drink_water` / `quench_thirst`. Declare it local-only in the activity definition and offer it at every hotel interior location, including guest rooms, corridors, staff posts and stair landings, to express the current fixed premise that hotel water is on and plentiful. Set activity capacity at least to the location's occupancy capacity. Use a 60-second activity with a -0.3 thirst effect. Keep lounge social alcohol absent from thirst options; its future recreation/social semantics are Stage 7a JIT work.
- During the no-Jev bootstrap, guests and staff may take a short local water activity when their own thirst crosses its ordinary threshold and a source is present. It does not move them or cancel their current location; it does not create food, a meal break or a duty outcome.
- A completed `eat` activity reduces hunger by `0.75` on the normalized scale. A full meal must move even a person at the hunger cap below the `0.30` food-offer threshold so the same meal need does not immediately re-trigger; subsequent pressure rises through the shared hunger rate. This is a meal-completion effect, not an extra ongoing rate.
- Increment the Jev contract and bootstrap ruleset at their single canonical declarations because packet meaning/activity identity and bootstrap generation behavior change. No compatibility path or database migration is needed for old runs; clear them before live verification.

## Implementation tasks

### Task 1: Define typed local hydration semantics

**Files:** `world/codex.py`, `world/rules.py`, `world/scenario.py`, `world/bootstrap.py`, `world/test_rules.py`, `world/test_decision.py`, `world/test_engine.py`, `world/test_bootstrap.py`.

- [x] In `world/test_rules.py::DriveDrivenOptionsTests`, add tests named `test_thirsty_person_gets_local_water_option`, `test_local_only_water_is_not_offered_as_a_remote_destination` and `test_lounge_drink_is_not_a_thirst_option`; in `world/test_decision.py`, assert the typed water label/effect appears in the frozen catalog packet.
- [x] Run `python manage.py test world.test_rules.DriveDrivenOptionsTests world.test_decision.DecisionProviderTests`; confirmed the new cases failed for missing local-only semantics before implementation.
- [x] Replace the thirst activity/intention identifiers with `drink_water` and `quench_thirst`; define the activity as 60 seconds with a -0.3 thirst effect.
- [x] Add a typed `local_only` activity-definition field, defaulting false; make `build_options` suppress remote targets for a local-only activity while preserving a same-location option. Keep this generic property in the typed catalog, not a special case for water in `build_options`.
- [x] Prove the remote-target negative test fails for the intended reason by temporarily removing the locality filter, restore it, then rerun the focused command and confirm green.
- [x] Set the single canonical `CONTRACT_VERSION` to 13. Search runtime Python for `drink` and `obtain_drink`; removed stale runtime references while retaining negative assertions. API/UI labels continue to project from the typed catalog, so no UI-specific label map is added.
- [x] Update existing scenario, bootstrap, and engine test callers to the renamed activity and intention so the repository never ships a dangling live `drink` code. This is a vocabulary-only migration; Task 2 distributes local water to all hotel locations, and Task 3 changes bootstrap routines and histories.
- [x] Run `.venv\Scripts\python.exe manage.py test world.test_rules.DriveDrivenOptionsTests world.test_decision.DecisionProviderTests world.test_bootstrap world.test_engine`; 72 tests passed. Search confirmed no stale runtime identifiers.

### Task 2: Declare plentiful hotel water and remove the thirst queue

**Files:** `world/scenario.py`, `world/test_bootstrap.py`, `world/test_rules.py`, `world/test_engine.py`.

- [x] Add a scenario test named `test_hotel_water_is_offered_at_each_interior_location` that checks the generated location catalog, including dynamic guest rooms, contains a `drink_water` offering and capacity at least equal to that location's occupant capacity.
- [x] Run `python manage.py test world.test_bootstrap.HotelBootstrapKnowledgeTests.test_hotel_water_is_offered_at_each_interior_location`; confirmed 14 generated locations failed before changing scenario data.
- [x] Declare `drink_water` at every hotel interior location, including guest rooms, corridors, stair landings, staff spaces, kitchen, public rooms and staff posts. Each declaration uses capacity no lower than occupant capacity.
- [x] Remove the old `drink` lounge activity/capacity and bootstrap public water destination. No social alcohol activity or alcohol effects were added.
- [x] Verify the scenario/catalog accepts each declared activity. In `world/test_engine.py`, add a lifecycle test proving multiple people may hydrate at one location without a capacity wait; a capacity-one negative run failed because one person remained in service. The focused scenario/rules/engine tests passed (40 tests).

### Task 3: Generate meal history from windows and individual shift timing

**Files:** `world/bootstrap.py`, `world/scenario_contract.py`, `world/test_bootstrap.py`.

- [x] In `world/test_bootstrap.py::HotelBootstrapKnowledgeTests`, add tests named `test_guest_meal_events_are_inside_declared_windows`, `test_each_staff_member_eats_after_waking_before_shift`, `test_meal_and_water_records_drive_handoff_pressures`, and `test_meal_history_replays_and_varies_by_seed`.
- [x] Run the named bootstrap tests before implementation; they failed on off-window restaurant meals, missing staff meals, absent before/after pressure traces, and lack of qualifying history variation.
- [x] Define `BREAKFAST_WINDOW` (07:00-10:00) and `LUNCH_WINDOW` (12:00-14:00) once in `world/scenario_contract.py`; reuse those constants for bootstrap filtering and tests. No 18:00 bootstrap dinner was added.
- [x] For guests, generate hotel meal opportunities only in those windows and only when their hunger and situation support eating. The restaurant must be reachable and queue/service time must fit before closing; an after-queue check skips a meal if it will overrun. Seeded offsite meals are possible for guests still outside, with a skip option. Location and history distinguish restaurant from offsite; no room meal is labeled as room service. Local water remains a separate typed activity.
- [x] Generate each staff member's shift arrival and offsite commute first, then select the latest feasible meal window. Staff commute from offsite to the hotel, arrive in the lobby, move to the staff room, eat, and move to their post; the schedule includes commute, in-hotel travel and meal duration. Eligible thirst creates separately traced local water.
- [x] Record meal window/time/location/person, previous meal reference and seeded choice basis in the causal bootstrap events. Water has separate sourced events and references. Meal and hydration effects use typed activity definitions and shared pressure arithmetic; snapshots copy state so later accrual cannot mutate past event payloads.
- [x] At staff posts, only threshold-eligible local water is considered during the bootstrap shift; no restaurant food or unrelated leisure is processed.
- [x] Update the single `BOOTSTRAP_RULESET_ID` declaration as bootstrap semantics change; no duplicate version literal was added elsewhere. Version 7 records staff offsite commute and hotel arrival before the pre-shift meal.
- [x] Implement the bootstrap choices and event-derived pressures. Meals remain need and circumstance gated; impossible hotel meal completion after queueing is recorded as skipped.
- [x] Run focused bootstrap/rules/decision/engine coverage. Same-seed meal records replay, a different seed varies them, and focused cases cover windows, pre-shift ordering, offsite location truth, absent guests, staff hydration, and causal pressure effects.

### Task 4: Evaluate the 100-person calm-hotel baseline

**Files:** `world/test_bootstrap.py` for bounded deterministic contract tests; evidence only in the PR description, not a committed test-result file.

- [x] Run 20 deterministic, direct-bootstrap 100-person populations using consecutive documented seeds, without Jev. Report staff/guest hunger and thirst mean/threshold/cap ranges, meal-window counts, arrivals/outings/wetness and clock/handoff correctness. Treat population statistics as diagnostics; do not tune code to one selected percentile.
- [x] Compare an intentional negative fixture with day-one meals removed; it reproduces higher handoff hunger from the prior-day meal. The meal-effect contract test failed when the prior `-0.25` completion effect was restored: at maximum hunger it left `0.75`, still above the `0.30` food threshold. With the selected `-0.75` effect, one full meal takes maximum hunger to `0.25` before ordinary subsequent accrual.
- [x] Verify the same seed reproduces persisted people and all 4,726 ordered event rows exactly, another seed changes the persisted state/history, and storm 16:00/live start 18:00 stay fixed.

**Task 4 outcome (seeds 61308-61327, 100 people each, scripted provider, no Jev):**

- Each seed had 89 guests and 11 staff. With the typed `eat` effect set to `-0.75`, guest mean hunger ranged 0.40-0.44; 51-58 guests per seed remained at/above the 0.30 offer threshold and 0-5 were capped. Guest mean thirst ranged 0.35-0.50, with 35-54 at/above threshold and 13-29 capped. Staff mean hunger ranged 0.51-0.55, with all 11 above threshold and none capped; under ruleset v7, staff mean thirst ranged 0.16-0.30, with 0-8 at/above threshold and none capped.
- Guests eating at the hotel averaged 54.9 breakfast participants (46-63) and 38.0 lunch participants (34-42); all 11 staff had a pre-shift meal in each seed. Offsite meals varied from 24-40 people; 0-2 impossible window completions were skipped. Same-day arrivals ranged 18-34, day outings 3-12 and wet people at handoff 6-14. Hotel meals fit their declared windows and fixed storm/handoff times were correct in 20/20 seeds. The v7 sweep includes the seeded offsite staff commute and movement to the staff room before eating.
- Paired evaluation using the same 20 seeds with the previous `-0.25` meal effect produced guest mean hunger 0.809, all 89 guests above threshold and an average 22.15 guests capped; staff mean hunger was 0.995. The change reduces the artificial handoff hunger wave. It does not solve staff meal breaks or establish calibrated need distributions; all 11 staff still cross the ordinary hunger offer threshold before the 18:00 handoff, a concrete issue to inspect in the live checkpoint and carry to Stage 7a if on-duty choices leave coverage.
- These are deterministic no-Jev bootstrap diagnostics measured in rolled-back database transactions, not live-run behavior or population calibration. The two sweeps each took about 32 seconds, including database create/read work.

### Task 5: Bounded live checkpoint and UI inspection

**Files:** `.agents/roadmaps/version-two/feature-map.md`, `.agents/roadmaps/version-two/roadmap.md`, this plan.

- [x] Confirm local health and migration state before running. `/api/health/` reported `status: ok`, MySQL, SimPy, `schema: current`; `manage.py migrate` reported no pending migrations. Existing API/UI instances were used; no application code changed during live inspection.
- [x] Run a fresh 100-person scripted v7 sample (Run 124, seed 61308) to 18:15:02. It persisted 12 boundaries, 118 decisions, 5,242 events and 118 activities. The API-driven sample used 155 advance requests and about 50 wall seconds; this includes per-request overhead and is not an engine-only performance benchmark.
- [x] Retain the earlier 100-person real-Jev result as a version 6 packet-scale finding (Run 94, seed 61309): the provider answered 77 of 88 initial requests; one 102,476-byte packet with 179 options exceeded the Jev client's 75 KB guard, leaving 10 pending and preventing boundary application. The largest packet was 102,833 bytes with 180 options. This is the measured trigger for 6d.1, not proof that v7 has been tested at this scale; do not repeat the full wave before packet scale is addressed.
- [x] Complete a bounded real-Jev v7 sample at 12 people (Run 125, seed 61310). The configured Jev route applied all 22 decisions over six boundaries to 18:15:23 in about 6.4 seconds wall time. Choices included 9 staff restaurant meals, 4 kitchen task acceptances, 3 local-water choices, 2 staff-room rests, 2 lounge-TV choices, one guest lounge-TV choice and one staff read. This small sample is a signal to test staff coverage and meal windows, not a population claim; staff break/shift coverage remains Stage 7a.
- [x] Progress a fresh 12-person scripted v7 run (Run 126, seed 61311) through the next-day housekeeping window to 09:20:41. The room was observed empty, so no occupant knock/request was required. Cleaning began at 09:03:55 and completed at 09:13:55; the 600-second cleaning task took 835 seconds total from task claim, including travel. The persisted causal trail and current positions matched, and the UI showed Run 126 and the housekeeper state. This verifies the empty-room path, not occupied-room consent.
- [x] Verify v7 ruleset identity, second-resolution clock, person location, current activity, task outcome, local water choices and causal trail in the UI. The short v7 Jev and scripted samples do not establish calibrated need distributions or full-population real-Jev behavior.
- [x] Update the feature map and roadmap with the results and limits. Close Stage 6c as a bounded diagnostic; move the measured 100-person packet overflow to the finite 6d.1 prerequisite before manager-directed choices. Keep automated PR #63 consent/refusal/silence coverage distinct from the empty-room live UI path.
- [x] Run the backend test suite, migration check, Django check, frontend lint/build and `git diff --check` on the final source and documentation.
- [x] Commit the bounded checkpoint and fixture corrections, obtain a fresh exact-head review, resolve findings, merge into `codex/version-2-simpy` only on green, then fast-forward the integration checkout (PR #64 merged as `261be64`).

### Stage 6c outcome and limits

Bootstrap implementation and paired 20-seed 100-person diagnostics are complete under ruleset v7. The v7 staff commute records offsite departure, hotel arrival and in-hotel movement before the staff-room meal. A 100-person scripted run reached 18:15; a real-Jev 12-person run completed 22 decisions to 18:15; and a 12-person overnight scripted run showed a housekeeper arriving to an observed-empty room and completing timed cleaning. The UI showed seconds, location, activity and causal outcome correctly after selecting the saved run.

The version 6 attempted 100-person real-Jev boundary did not apply because one frozen packet exceeded the provider request limit. The v7 12-person Jev run does not prove 100-person feasibility; Stage 6d.1 must repeat that scale measurement against current code. The v7 live housekeeping sample did not exercise an occupied-room knock; PR #63 automated engine/API tests cover permission, refusal, silence and owner-scoped information. Stage 6c is closed as a diagnostic with these boundaries. Stage 6d.1 addresses packet growth before manager choices add more options.

## Explicit exclusions

- Live breakfast/lunch/dinner availability windows, guest food queues, serving demand, cook throughput or prepared inventory.
- Staff shift coverage, in-shift meal refusal/defer, staff-room live meal activity and break scheduling. Stage 7a must ensure hunger does not make on-duty staff leave to eat at the guest restaurant; only a feasible chosen break should make the staff-room meal available.
- Room service, reception ordering, alcoholic drink effects, utility outages, food/water scarcity, spoilage/degradation, migrations for old runs, and outbreak mechanics.
