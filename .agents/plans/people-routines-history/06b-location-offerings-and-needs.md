# Location Offerings and Personal Needs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace hard-coded food, rest and leisure choices with person-known hotel offerings whose access, timing, resource use and effects are carried out by the engine.

**Architecture:** Fork snapshot v11 to v12 and register v12 as the only current version. Store stable offerings in scenario state and store each person's sourced knowledge of those offerings separately from actual resource and power availability. Jev selects from engine-generated, person-specific offering choices; the engine owns travel, access, stock, time, effects, failure and replay events. Add a bounded leisure need to the existing needs and scheduling model, and present the selected person's needs and current activity in the playback panel.

**Tech Stack:** Django, Python, MySQL, React, Phaser, Jev Choice, pytest.

**Spec:** `.agents/specs/staff-duties-and-tasks.md` section `Needs and location offerings`; `.agents/plans/people-routines-history/roadmap.md` stage 6b; ADR-0002, ADR-0008, ADR-0011 and ADR-0012.

**Execution Strategy:** `executing-plans` inline. Snapshot generation, decisions, time advancement and resource effects share a replay boundary; keeping them in one implementation context reduces state-contract drift. Request a fresh exact-head subagent review before merge.

## Global Constraints

- Version 12 is the only registered current snapshot and Jev context contract; no backward compatibility is required. Clear incompatible test runs when needed.
- Jev sees only the person's profile, needs, known offerings, recorded observations and engine-generated options. Never expose actual inventory, power or access when that person has not observed it.
- The engine alone determines route, room permission, actual resource and power availability, activity duration, effects, interruption and outcome.
- A guest cannot enter another guest's bedroom through an offering. Under-13 dependents never travel alone; use the existing guardian proposal and response mechanics for group movement.
- Keep existing room-access, relationship, conversation and family behavior unless an offering directly integrates with it. Kitchen preparation, shared work, manager delegation, rescue and infection changes remain out of scope.
- Do not run the full local gate. Run the focused checks named below; the repository pre-commit hook runs the full gate on commit.
- For each behavior test, prove the intended failure by first running it against the old or deliberately broken behavior. Keep long population runs out of the regular test path.

## Review Focus

1. Actual resource or power state must not leak into choices before personal observation; a stale known offering can fail on arrival and teach only the person who encountered it.
2. A family proposal must preserve the offering destination and purpose through child responses and alternate-destination review, without allowing a young child to travel alone.
3. Concurrent service use must never consume negative stock or grant need effects without a successful activity; retries for an observed unavailable offering must not loop.
4. Interrupted sleep, eating or leisure must receive only the effect earned by recorded progress, and a scheduled completion must not apply effects twice.
5. Need thresholds and activity completion must create decision reasons only at meaningful boundaries; ordinary time progression must not ask Jev every tick.
6. Public offering starts record their participant and only visible co-present observers; each observer's evidence links to the event without triggering a decision by itself.

## Current Seams at Execution

The merged main checkout is snapshot v11. `v11.intentions` extends v9 recreation choices and older hard-coded `seek_food`, `rest_here` and `find_room` options. `v11.simulation` wraps v9 resolution; `v4.approaches` starts `eating` and `rest` activities and applies their effects; `v4.travel` advances elapsed time and specially completes wait, rest, interaction, eating, downtime and recreation. Need accrual is hard-coded in `v4.schedule.next_need_boundary` and `v4.travel._advance_elapsed`. The playback API already includes needs, while the Phaser person panel displays activity kind and status but not need values. Confirm these call paths before editing and make v12 the sole live dispatch path.

## Task 1: Add v12 offering data and person knowledge

**Files:**

- Create: `backend/simulation/domain/v12/__init__.py`
- Create: `backend/simulation/domain/v12/person_state.py`
- Create: `backend/simulation/domain/v12/perception.py`
- Create: `backend/simulation/domain/v12/scheduler.py`
- Create: `backend/simulation/domain/v12/scenario.py`
- Create: `backend/simulation/domain/v12/offerings.py`
- Create: `backend/simulation/domain/v12/intentions.py`
- Create: `backend/tests/test_6b_offerings.py`
- Modify: `backend/simulation/domain/versions.py`
- Modify: `backend/tests/test_v9_person_state.py` (refresh the former current-contract tests to v12)
- Modify: `backend/tests/test_versioned_rules.py` (refresh the active snapshot expectation to v12)

**Consumes:** v11 scenario, v11 person context, current location/connection and room-access data. **Produces:** `generate_scenario_v12(seed)`, `location_offerings(rooms)`, person `known_offerings`, v12 contract validation and the registered v12 handler.

- [x] Add a failing registry test showing that v12 is the only current version and its scenario, choices, context and evolution dispatch together.
- [x] Add scenario tests for stable offerings at the restaurant (meal and drink), lounge (drink, television, games), each guest's own bedroom (rest, sleep, reading) and staff room (short rest). Check stable IDs, duration, needs threshold, requirement, resource cost and effect fields.
- [x] Add person knowledge tests: all people know the public restaurant and lounge offerings at start; a guest knows only their assigned bedroom offerings; staff know the staff-room rest offer; no one gains another guest's bedroom offering. Each entry records `offering_id`, source and observed time. Do not copy actual stock or power into personal knowledge.
- [x] Add seeded initial needs using the existing independent scenario RNG: hunger 200-450, thirst 100-300, fatigue 0-15, and recreation 0-10. Add configuration rates of hunger 60/hour, thirst 35/hour, fatigue 5/hour and recreation 3/hour; set urgent need thresholds to hunger 500, thirst 400, fatigue 100, recreation 30. Preserve the seven-day duration and 18:00 start.
- [x] Add v12 state/context semantics with recreation normalized from raw 0-100 into Jev's 0-1 range and a definition that says higher means more unmet leisure. Keep all other needs normalized using the configured fatal or travel thresholds and declare the effect of every scale.
- [x] Implement v12 as the only version registry entry; fork v11 perception and scheduler, add known offerings and the activity/need contract, and test unsupported v11 snapshots are rejected on the active path.
- [x] Run `pytest -q backend/tests/test_6b_offerings.py backend/tests/test_versioned_rules.py backend/tests/test_v9_person_state.py` from `backend`; check that tests fail when the known-offering projection or version registration is temporarily removed, then restore and rerun.

## Task 2: Generate typed choices from known offerings

**Files:**

- Modify: `backend/simulation/domain/v12/intentions.py`
- Modify: `backend/simulation/domain/v12/offerings.py`
- Test: `backend/tests/test_6b_offerings.py`
- Test: `backend/tests/test_v8_family_travel.py`

**Consumes:** `LOCATION_OFFERINGS`, each person's `known_offerings`, v11 decision choices and routes. **Produces:** `available_decisions_v12(state, person_id)` that returns typed local-use or travel-to-offering options and preserves all unrelated v11 choices.

- [x] Add option tests proving a person receives meal, drink, rest, sleep or leisure choices only when the corresponding personal need passes that offering's threshold, the offering is known, and the person is at or knows a feasible route to its place.
- [x] Add a negative privacy test proving zero food, zero water and lost power do not silently remove an offering from a person who has not observed those facts. Suppress only an offering that this person recorded as unavailable; a newer personal observation can make it eligible again.
- [x] Add age and room tests: under-13s never receive a solo travel-to-offering option; they can use a suitable offering at their current location. A guardian's travel option retains `offering_id`, `purpose` and destination through follow/fallback; another guest's bedroom offering is never shown as authorized access.
- [x] Generate `use_offering` for a known local offering and a typed travel option for a remote known offering. For an adult with dependents, wrap travel using existing `_proposal`; use the actual offering destination, not an amenity shortcut.
- [x] Do not offer unrelated locations as alternate destinations for an offering trip. The initial offerings are location-specific; a child may follow, hesitate or refuse, but cannot negotiate an alternate place that does not provide the selected offering. After arrival, each present dependent can choose a locally known, age-appropriate offering from their own options.
- [x] Remove v9's one-off recreation options and v4's hard-coded food/rest approaches from the v12 decision menu when their corresponding data offerings are available. Preserve unrelated safety, family, conversation and room-access choices.
- [x] Run the focused offering and family tests (226 passed in the final focused suite); removing the known-offering projection was verified to fail the negative context test, then restored.

## Task 3: Start and complete timed offering activities

**Files:**

- Create: `backend/simulation/domain/v12/simulation.py`
- Modify: `backend/simulation/domain/v12/offerings.py`
- Modify: `backend/simulation/domain/v4/approaches.py`
- Modify: `backend/simulation/domain/v4/travel.py`
- Modify: `backend/simulation/domain/v4/interruptions.py`
- Modify: `backend/simulation/domain/v12/simulation.py` (participant and observer links for offering starts)
- Modify: `backend/simulation/domain/v12/intentions.py`
- Test: `backend/tests/test_6b_offerings.py`
- Test: `backend/tests/test_timed_travel.py`

**Consumes:** validated offering choice, actual world location/resources/power, current route and existing activity clock. **Produces:** a serialized `offering` activity with offering ID, purpose, owner, place, start, finish, progress, paid resource cost, per-need effects and outcome status.

- [x] Add falsifiable local and remote tests: local use completes only at the offering location; remote travel begins the selected activity on arrival after rechecking access and resources, and effects apply only through its timed completion.
- [x] Carry the current intention ID through offering travel so the engine can complete the route without a worker error when the person arrives; the first real Jev run exposed the missing link, the arrival test failed before the fix, and it now passes.
- [x] Dispatch remote offering arrival through the v12 completion hook so the selected activity starts only after arrival and availability revalidation, then completes through the shared activity lifecycle. The exact-head review found that arrival otherwise discarded the selected offering; the revised solo and family tests fail against that behavior and now assert arrival, start and completion.
- [x] Test every offering's configured duration, need effect and resource cost; verify a completed meal consumes one serving and timed activity effects apply with needs clamped at zero.
- [x] Test actual availability at encounter: exhausted stock, lost power and missing equipment record a failed attempt and private unavailable observation without starting an activity or granting effects. Frozen choices cannot overdraw stock.
- [x] Test two people competing for the final meal: the first begins; the second fails without overdraft or benefit. The failure records its offering and reason.
- [x] Apply effects proportionally to recorded progress and retain only earned effects on interruption; test the interrupted-meal path, including no later completion effect. Power loss is checked at activity start; runtime power-loss interruption remains to be exercised when the scenario can change power during an activity.
- [x] Integrate v12 choice resolution and activity completion into travel and time advancement. Preserve offering identity through family proposals and approach allowlists; record stable start, failure, interruption, progress and completion events.
- [x] Link each public offering start to its participant and visible co-present observers; store a personal, source-linked observation for each witness without waking Jev for passive co-presence.
- [x] Keep passive offering observations in personal history rather than the pending interruption queue. The first real Jev run showed that pending observations woke co-present diners immediately, causing repeated meals at simulated 00:00; the falsifiable witness test failed before this fix and now confirms the witness is not eligible for an immediate decision.
- [x] Run focused timed-travel, interruption and offering tests (226 passed in the final focused suite; worker replay coverage also passed in the migration-focused run); removing the final-stock check and progress calculation each made its test fail for the expected reason.

## Task 4: Advance needs and offer decisions only at boundaries

**Files:**

- Modify: `backend/simulation/domain/v4/schedule.py`
- Modify: `backend/simulation/domain/v4/travel.py`
- Modify: `backend/simulation/domain/v12/person_state.py`
- Modify: `backend/simulation/domain/v12/offerings.py`
- Modify: `backend/simulation/domain/v12/perception.py`
- Test: `backend/tests/test_6b_offerings.py`
- Test: `backend/tests/test_v4_purposeful_waiting.py`

**Consumes:** v12 configured hourly rates, existing need thresholds, and offering activity progress. **Produces:** deterministic scheduled need crossings and the next relevant decision boundary.

- [x] Replace duplicated hard-coded need rates in `next_need_boundary` and `_advance_elapsed` with one v12 configuration mapping. Keep legacy handlers on their fallback rates and behavior.
- [x] Add tests that each need grows at its configured rate, recreation caps at 100, threshold crossings produce one urgent-need reason, and no repeated decision is scheduled while the value remains beyond the same threshold.
- [x] Test activity effects and need growth across an exact hour boundary and deterministic replay. A need change below threshold does not wake a decision; the configured threshold crossing, activity completion or interruption does.
- [x] Filter a same-offering retry after observed unavailability, while allowing an alternative known offering using a distinct resource or a newer personal availability observation.
- [x] Suppress offering starts while a person's offering activity is active or interrupted, and consume only the pending urgent-need observations for needs that the new activity addresses. A real run showed arrival wakeups plus stale hunger observations repeatedly restarting meals at one timestamp; the tests failed before each guard, then passed.
- [x] Verify duty remains the person's current intention while a meal choice is presented; selecting it consumes time, then the person can reconsider work after completion without engine-forced follow-through.
- [x] Run the focused need, scheduler, replay and offering test group (226 passed in the final focused suite); removing the configured-rate lookup made the rate/boundary test fail for the expected reason.

## Task 5: Show activity and needs, verify a real run and publish

**Files:**

- Modify: `frontend/src/components/HotelPlayback.tsx`
- Create: `frontend/src/components/HotelPlaybackDetails.tsx`
- Test: `frontend/src/HotelPlaybackDetails.test.tsx`
- Modify: `backend/simulation/api.py` only if the playback payload lacks offering activity or need data.
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: `.agents/plans/people-routines-history/06a-grounded-choices-and-conversation.md`
- Modify: `README.md` only if current snapshot/run instructions need an update.
- Modify: `docs/decisions/README.md`, `docs/decisions/0011-location-offerings-as-data.md`, `docs/decisions/0012-record-observed-co-presence-as-causal-events.md` (record the observable event-link decision)
- Test: `frontend/src/HotelPlayback.test.tsx`
- Test: `backend/tests/test_api.py`
- Test: `backend/tests/test_roadmap_progress.py`

**Consumes:** v12 playback state and recorded offering events. **Produces:** visible selected-person need values, a named offering activity and current status in the Phaser panel; closed 6a progress and accurate 6b dashboard progress; verified local v12 Jev run and PR #26.

- [x] Add a falsifiable UI detail-component test that displays hunger, thirst, fatigue and recreation pressure, and that an offering activity displays its human-readable label, status and completion time.
- [x] Add an API/playback test that v12 initial and committed snapshots return offering activity, need values and linked events without exposing another person's private offering knowledge.
- [x] Update the plan/dashboard task checkboxes after each task, mark 6a complete with merged PR #25, and keep stage 6b in progress until implementation and review closeout.
- [x] Run focused backend tests for offerings, version dispatch, API playback, scheduling, family travel, access, interruption and replay (226 passed plus the migration-focused worker replay tests). Build the frontend and run its focused playback tests (11 passed, build succeeded). Keep the long population test marked `integration`, outside the regular test path.
- [x] With local API, worker and frontend confirmed aligned at v12 and the configured Jev provider available, create fresh seeded runs and observe local and remote meal completion. Jev via OpenRouter selected a local meal and, separately, travel to the restaurant; the remote meal started after two travel legs and completed at the restaurant. Both runs consumed one food serving, reduced hunger, and exposed linked activity events through playback. The co-present witness has a source-linked history entry and no pending wakeup. Live runs also exposed missing travel metadata, active-offering repeats and remote arrival dispatch; each now has a failing-before-fix test and is fixed.
- [x] Update README and the 6b roadmap row, run `git diff --check`, commit coherent changes, push/update PR #26, and obtain a fresh exact-head review. Fix findings and rerun affected checks. Merge only on a clean fresh review with required checks green, then fast-forward the main checkout and keep the goal moving to stage 6c. Completed in merged PR #26 (`a06618f`).

## Stage Exit

An ordinary new run starts at 18:00 with v12 only. People receive meal, drink, rest, sleep and leisure options from scenario offering data and their own knowledge. Movement and under-13 family constraints are honored. Arriving without choosing an activity does not change needs. Shared food and water cannot be overdrawn; unavailable stock or power produces a person-scoped failed observation and later reconsideration. Timed activities apply only earned effects, leisure pressure grows and recovers within 0-100, and decisions occur at meaningful boundaries. The Phaser person panel makes current needs and activities visible, and a real Jev-backed run demonstrates the lifecycle.
