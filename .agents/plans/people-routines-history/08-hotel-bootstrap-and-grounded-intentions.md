# Hotel Bootstrap and Grounded Intentions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task by task. Keep the checkboxes current.

**Goal:** Generate a coherent hotel day from midnight to 18:00, then let the live engine and Jev continue from the resulting people, activities and needs.

**Architecture:** Add a seeded, rules-driven bootstrap with compact baseline, chronological activities and provenance-linked history. At handoff translate bootstrap clock values to live elapsed time, preserve ongoing work and travel, and offer grounded intention/activity choices at meaningful live decisions. The engine owns time and effects; Jev chooses among feasible alternatives. Build on the current v15 adapter and v14 implementation after rechecking main at execution.

**Tech Stack:** Python, Django, MySQL, React, Phaser, Jev Choice, pytest.

**Spec:** `.agents/specs/hotel-bootstrap-and-grounded-intentions.md`; ADR-0002, 0003, 0005, 0011, 0012, 0013 and 0016.

**Execution Strategy:** `executing-plans` inline; the state, event scheduling, decisions and handoff share ordering and replay contracts. Obtain fresh independent review before merge under the user's normal workflow.

## Constraints and current seams

- Refresh against merged main before execution. At planning time `domain/v15.py` wraps v14 and is registered via `domain/versions.py`; v14 scenario builds on v12, assigns role duties and independently draws needs, while v2 assigns random intentions earlier. Replace those draws as starting authority, rather than layering bootstrap on top of inconsistent values. `v4/travel.py` advances needs in whole hours and `v4/schedule.py` calculates thresholds; examine both before changing time accounting.
- A new run must use one authoritative rules version propagated through scenario, worker capability, decisions and replay. Clear disposable old runs as authorized; do not build old-run compatibility. Persist random state, initial snapshot, causal history and pending schedule. Freeze decision requests at a consistent boundary.
- No Jev calls during bootstrap. Live state uses elapsed seconds from 18:00; bootstrap uses its own pre-start time. Events exactly at 18:00 resolve in a documented deterministic order once. Preserve privacy and existing accessible room and task semantics. Children remain outside the live critical path.
- Version 17 uses an adult-only active population. Keep minor agency, guardian/dependent choices and child-specific travel out of generated runs while preserving their prior versioned implementation for later separate work.
- Scenario starts with one infected guest. Apply its existing infection seed at the appropriate live boundary; do not accidentally let bootstrapping advance or duplicate outbreak effects. Stage 7 infection progression remains later work.
- Use reproducible seeds and stable per-person streams; all people present inside at 18:00. Keep long sweeps and paid evaluations outside the ordinary test suite. No paid Jev call without an explicitly bounded evaluation in the plan.
- Follow repository test rules: add behavioral tests only for real gaps, prove each new test fails by breaking the behavior it covers, then restore. Run focused checks; the pre-commit hook runs the full gate.

## Review focus

1. A meal that changes hunger must agree with activity and history; event or knowledge without a valid source must not leak to Jev (tasks 2-4).
2. Boundary activity, travel, scheduled work and random state must survive restart and replay without duplicating effects or processing an event twice (tasks 2-3, 6).
3. A hungry person retains meaningful alternatives and an eligible rest option is derived from actual needs, not an unrelated random initial intention (task 4).
4. Reviews happen for real causes, not every scalar update; continuing duty does not cause a same-time decision loop (task 5).
5. Exposure, off-grid arrival and inclusive/exclusive 16:00 and 18:00 cases yield consistent wetness and room/location state (task 3).

## Task 1: Establish version and bootstrap state contract

**Files:** `backend/simulation/domain/versions.py`, `backend/simulation/domain/v15.py`, new next-version domain package under `backend/simulation/domain/`, `backend/tests/test_scenario.py`, `backend/tests/test_replay.py`.

- [x] Inspect current version registration, scenario initialization, saved random state, run creation, snapshot validation, worker heartbeat and replay. Choose the next version from the single active version definition, and register its complete handlers; document the actual version selected in the implementation. **JIT finding:** merged main is v15 (`domain/v15.py`) and v14 scenario independently draws needs after v2 assigned random intentions. Separate 6f branch already uses v16, so bootstrap version is v17 on this branch; 6f must refresh/rebase its version registration when resumed. Current `versions.py` derives current from the v15 module and worker status consumes registry constants; create-run dispatches through `scenario_for_version`. Random state is present in scenario and moment replay paths.
- [x] Define a bootstrap result containing final world state, baseline provenance, ordered significant events, person-specific histories, clock origin and random state. Use explicit pre-start timestamps and conversion to live elapsed time; preserve source IDs and stable ordering. Do not schedule negative-time work into the live scheduler.
- [x] Remove inherited random guest intentions and independent initial need assignments from the new generation path. Seed the initial infection only once at the prescribed handoff, preserving existing scenario semantics.
- [x] Add behavioral coverage showing a newly created run, worker and request use compatible version identities, generated snapshot stays isolated, and replay uses persisted bootstrap state. Demonstrate each test can fail, restore, and run `..\.venv\Scripts\python -m pytest tests/test_scenario.py tests/test_replay.py -q` from `backend` plus the focused new test file.

## Task 2: Baseline, activities and need progression

**Files:** new bootstrap modules in the selected next-version package; `backend/simulation/domain/v4/travel.py` and schedule/offerings seams only where needed; focused new `backend/tests/test_bootstrap.py`.

- [x] Generate people, party rooms, staff, and a compact midnight sleep baseline. Separate baseline facts from simulated events. Use per-person seeded random streams so one person's draw does not perturb unrelated people's routines or the live outbreak RNG.
- [x] Generate each person's bounded lead-up timeline for sleep/wake, meals with drinks, rest or recreation, shifts, check-in and travel; globally order the resulting events and coalesce shared meals into one event with participant histories. Keep off-grid arrivals explicit and route only through known hotel connections. **Ruling:** bootstrap generation uses deterministic per-person schedules and a final globally ordered event record, not a second tick/event-processing loop. This is bounded, cheap lead-up generation; shared state changes and unresolved conflicts remain outside its current scope. A 100-seed sweep averaged 0.11s per run.
- [x] Apply needs with fixed-point elapsed-time accumulation and configured rates matching the live v14 mechanics; record need effects once when meals or activities complete. The rate is constant during bootstrap, so no rate-change carryover is needed. Bootstrap does not consume live hotel resources or fuel.
- [x] Cover sleeping/waking, breakfast and lunch timing (including a configured later lunch that raises hunger at mealtime), shared event provenance, person-specific meal-start needs, applied effects, travel durations, rest/recreation and interval partition equivalence. Prove relevant new behaviors fail under a targeted break and restore; run the focused tests.

## Task 3: Storm, wetness and 18:00 cutover

**Files:** bootstrap modules; next-version scenario and activity adapters; `backend/simulation/domain/v4/travel.py`, person-state and history seams as necessary; `backend/tests/test_timed_travel.py`, new bootstrap tests.

- [x] Generate a varied storm return window from 16:00 through 18:00 for off-grid guests, while preserving room assignment and staff shift state. Late-arriving guests check in before the storm. Road closure remains sourced to the manager and reception staff from the inherited hotel briefing; guests retain no unsourced road claim.
- [x] Add a sourced wet condition on arrival, expose it as a condition in the live Jev packet, and clear it deterministically after indoor drying. Arrivals still wet at 18:00 receive a versioned live-clock clear event. Wetness is a condition, not a new scalar or an automatic action.
- [x] At the 18:00 handoff, set live elapsed time to zero and display origin to 18:00, preserve scheduled condition clearing and shift reviews, verify all 100 people occupy hotel locations, and preserve the single initial infection and its deadline.
- [x] Cover 15:59:59/16:00 storm exposure, arrivals through 18:00, early versus late drying, guest room assignment/check-in, staff shift coordinates and next scheduled condition clear. Assert guest packets do not contain the staff-only road closure briefing. Prove the boundary and privacy tests can fail, restore, and run the focused tests.

## Task 4: Grounded intention and activity selection

**Files:** next-version intention/offerings adapters, scenario, perception and simulation handlers; `backend/simulation/domain/v14/intentions.py`, `offerings.py`, `person_state.py`, `perception.py` as integration seams; `backend/tests/test_intentions.py`, `test_intention_lifecycle.py`, `test_6b_offerings.py` and focused new tests.

- [x] Generate intention/activity pairs from feasible, known offerings and current needs, while retaining competing choices. Remove low-hunger food and low-fatigue rest choices, and suppress hide without perceived danger. Preserve existing access and privacy checks.
- [x] Translate a selected pair to the existing activity executor and persist its intention and option provenance. Keep existing completion, failure and interruption behavior; the bootstrap handoff itself does not assign an intention or wake everyone.
- [x] Extend the v17 person-state contract with clock origin, bootstrap history provenance, wet condition and staff shift semantics while retaining normalized needs, profile, personal knowledge, recent history, relationships and offered options.
- [x] Test low/high need menus, reachable rest, hide suppression, selected pair execution and trace, and provider contract validation; run focused lifecycle/offering tests.

## Task 5: Need, duty and danger reviews

**Files:** next-version scheduler, activity and pressure adapters; `backend/simulation/domain/v4/schedule.py`, `travel.py`, `interruptions.py`; `backend/tests/test_v9_scheduler_boundaries.py` and focused new tests.

- [x] Reuse the v14 need thresholds and scheduling semantics through the registered v17 adapter. Moderate need and observed credible danger retain their existing wake rules; panic changes alone do not wake a decision.
- [x] Retain existing feasible work/need/danger alternatives, task progress and trigger/choice/outcome provenance when continuing under v17.
- [x] Run scheduler-boundary, offering and intention lifecycle coverage for need reviews, observed versus unseen danger, task behavior and no repeated same-time decision loop. V17-specific bootstrap and privacy cases are covered in the focused bootstrap tests.

## Task 6: Reproducible evaluation and closeout

**Files:** `backend/simulation/management/commands/` for a bounded evaluation command or existing evaluation package; focused tests; `.agents/specs/hotel-bootstrap-and-grounded-intentions.md`, roadmap and ADR only if decisions change.

- [x] Add the opt-in `evaluate_hotel_bootstrap` command, excluded from the regular test path. It reports runtime, event/history sizes and need/activity/location/intention distributions with seed/person invariant failures. A 100-seed run completed with zero invariant failures in 11.11s (0.11s per run); this single local sample is not a performance guarantee.
- [x] Inspect complete histories for a late guest, housekeeping, a guest arriving wet and a guest completing recreation; run a bounded real-OpenRouter probe on low/high hunger packets. Both calls selected the safety intention, while high hunger added the restaurant meal choice. Costs were $0.000289548 and $0.000290934; this two-call probe is exploratory and does not establish need sensitivity.
- [x] Run final focused backend tests and validate a disposable v17 run with the current worker and browser, including 18:00 display and person state. Focused checks passed (107 tests); the current API/worker reported required version 17 and compatible snapshots. Browser run `2c5a6bbc-6ce9-4007-94a3-2847bbc7b062` started with 100 adults and one bitten guest, rendered `Day 1 · 18:00:00`, and showed generated occupants and boundary events; it was stopped while its initial decision batch was pending. Keep slow seed sweeps out of the normal suite.
- [ ] Update checkboxes and roadmap, commit the implementation and any ADR changes, obtain a fresh independent review against the final head, resolve findings, then merge and fast-forward the main checkout under the user's established workflow.
