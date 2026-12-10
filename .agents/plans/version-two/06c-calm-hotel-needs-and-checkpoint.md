# Stage 6c: Calm-hotel needs and behavior checkpoint Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the artificial 18:00 hunger/thirst wave by deriving bootstrap needs from seeded meal histories, giving people quick local access to plentiful water, and verifying a believable calm-hotel run before Stage 6d.

**Architecture:** Keep bootstrap as a fast, seeded, no-Jev SimPy lead-up that records why and when each meal happened, then derives pressure with the existing shared rates. Model ordinary water as a typed, local-only activity offered by hotel locations; the lounge's social alcoholic drink is a separate future offering and must not satisfy thirst. Do not add live meal queues, service windows, staff shift/break enforcement, room service or inventory in this stage.

**Tech Stack:** Django, MySQL, React, SimPy, Pydantic codex, existing Jev adapter.

**Spec:** [Version-two roadmap, Stage 6c](../../../docs/v2/roadmap.md); [simulation invariants](../../../docs/v2/simulation-invariants.md); [feature map](../../../docs/v2/feature-map.md).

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

- [ ] In `world/test_bootstrap.py::HotelBootstrapKnowledgeTests`, add tests named `test_guest_meal_events_are_inside_declared_windows`, `test_each_staff_member_eats_after_waking_before_shift`, `test_meal_and_water_records_drive_handoff_pressures`, and `test_meal_history_replays_and_varies_by_seed`.
- [ ] Run `python manage.py test world.test_bootstrap.HotelBootstrapKnowledgeTests.test_guest_meal_events_are_inside_declared_windows world.test_bootstrap.HotelBootstrapKnowledgeTests.test_each_staff_member_eats_after_waking_before_shift world.test_bootstrap.HotelBootstrapKnowledgeTests.test_meal_and_water_records_drive_handoff_pressures`; confirm the new behavior cases fail on current code.
- [ ] Define `BREAKFAST_WINDOW` (07:00-10:00) and `LUNCH_WINDOW` (12:00-14:00) once in `world/scenario_contract.py`; reuse those constants for bootstrap filtering and tests. Do not add an 18:00 bootstrap dinner.
- [ ] For guests, generate meal opportunities only in those windows and only when their hunger and simulated situation support eating. A hotel `eat` option is available only if the restaurant can be reached and the meal can finish before that window closes. Preserve seeded choice variation and location truth: restaurant for hotel dining, offsite for a person outside; never write a room meal as room service. Not eating remains a valid outcome. Where thirst also meets its threshold, record local water as a separate ordinary-water activity/event, not as a hunger effect or lounge order.
- [ ] Generate each staff member's shift arrival first, then select the latest meal window with enough time for a meal before that arrival. Place the meal after waking and inside that window; if a late wake would make a 09:00 arrival impossible, move only that seeded arrival later enough to permit the meal, capped at 15:30. If thirst is eligible, record ordinary water separately at the staff meal location.
- [ ] Record meal window, meal time, location, person, last meal reference and choice/eligibility basis in causal bootstrap events. Record water consumption as its own sourced event alongside meals where selected. Derive final hunger and thirst from their own latest events using the shared pressure arithmetic. Keep event ordering stable at equal timestamps.
- [ ] While staff are at their generated work post during bootstrap, resolve only a due local hydration opportunity using the typed option and a seeded local choice; do not offer restaurant food during a shift or simulate unrelated leisure/duty behaviors.
- [ ] Update `BOOTSTRAP_RULESET_ID` once to `storm-hotel-bootstrap-v6`; do not duplicate the version string in tests, frontend or scenario data.
- [ ] Implement the bootstrap choices and event-derived pressures. For staff with waking time near a window edge, constrain their generated shift arrival only as needed to guarantee a breakfast/lunch meal before the existing 15:30 maximum; do not move a shift before 09:00 or after 15:30. Do not make meals automatic if a person is not eligible or physically able to complete them in the window.
- [ ] Run the focused bootstrap tests and confirm same-seed replay, different-seed variation, time-window bounds, pre-shift ordering and causal pressure effects. Include boundary-focused cases for shifts near window edges and guests absent from the hotel during a window.

### Task 4: Evaluate the 100-person calm-hotel baseline

**Files:** `world/test_bootstrap.py` for bounded deterministic contract tests; evidence only in the PR description, not a committed test-result file.

- [ ] Run 20 deterministic, direct-bootstrap 100-person populations using consecutive documented seeds, without Jev. Report per-seed staff/guest hunger and thirst means, threshold counts, caps, meal-window counts/omissions, arrivals/outings/wetness and clock/handoff correctness. Treat population statistics as diagnostics; do not tune code to one selected percentile.
- [ ] Compare an intentional negative fixture with day-one meals removed; it should reproduce rising hunger from the prior-day meal, proving the test/evaluation can expose the old mismatch.
- [ ] Verify same seed reproduces the persisted state/history and another seed varies choices/times without changing fixed storm at 16:00 or live start at 18:00.

### Task 5: Run the bounded live checkpoint and inspect the UI

**Files:** `docs/v2/feature-map.md`, `docs/v2/roadmap.md`, this plan.

- [ ] Clear disposable old runs with `python manage.py clear_simulation_runs`, apply/verify current migrations, restart one API/worker/UI instance per the runbook, and verify `/api/health/` reports `schema: current` before creating a fresh run.
- [ ] Create one fresh 100-person scripted run and a separate fresh 100-person real-Jev run; for the live run, stop the sample at 18:15 simulated time. Report provider, seed, simulated interval, wall time, decisions and actual choices separately; do not equate scripted distributions with Jev behavior.
- [ ] Use a small 12-person scripted run for the next-day housekeeping UI sequence, because it has one guest room and all 11 staff roles while avoiding a full-population day of unrelated decisions. Progress to the actual cleaning occurrence, then inspect request, occupant response or silence, entry/skip and recorded outcome alongside guest/staff profiles and decision explanations. Keep this run separate from the 100-person and real-Jev samples.
- [ ] Verify the second clock remains visible during progression, map locations and destinations match persisted state, local water produces no lounge trip/queue, and no universal 18:00 need wave appears. Record any remaining defects as bounded, named roadmap follow-ups instead of expanding 6c indefinitely.
- [ ] Update the feature map with Run 8 evidence and implementation/evaluation outcomes. Mark 6c closed only if the specified evidence is achieved; otherwise name the exact missing checkpoint and finite next plan.
- [ ] Run focused bootstrap/rules/decision tests, backend suite, migration check/application, Django check, frontend lint/build, and `git diff --check`. Update plan checkboxes from evidence. Obtain a fresh exact-head review, resolve findings, merge into `codex/version-2-simpy` only on green, then fast-forward the integration checkout.

## Explicit exclusions

- Live breakfast/lunch/dinner availability windows, guest food queues, serving demand, cook throughput or prepared inventory.
- Staff shift coverage, in-shift meal refusal/defer, staff-room live meal activity and break scheduling. Stage 7a must ensure hunger does not make on-duty staff leave to eat at the guest restaurant; only a feasible chosen break should make the staff-room meal available.
- Room service, reception ordering, alcoholic drink effects, utility outages, food/water scarcity, spoilage/degradation, migrations for old runs, and outbreak mechanics.
