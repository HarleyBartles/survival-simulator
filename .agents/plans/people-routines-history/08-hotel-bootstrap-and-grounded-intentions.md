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

- [ ] Inspect current version registration, scenario initialization, saved random state, run creation, snapshot validation, worker heartbeat and replay. Choose the next version from the single active version definition, and register its complete handlers; document the actual version selected in the implementation.
- [ ] Define a bootstrap result containing final world state, baseline provenance, ordered significant events, person-specific histories, clock origin and random state. Use explicit pre-start timestamps and conversion to live elapsed time; preserve source IDs and stable ordering. Do not schedule negative-time work into the live scheduler.
- [ ] Remove inherited random guest intentions and independent initial need assignments from the new generation path. Seed the initial infection only once at the prescribed handoff, preserving existing scenario semantics.
- [ ] Add behavioral coverage showing a newly created run, worker and request use compatible version identities, generated snapshot stays isolated, and replay uses persisted bootstrap state. Demonstrate each test can fail, restore, and run `..\.venv\Scripts\python -m pytest tests/test_scenario.py tests/test_replay.py -q` from `backend` plus the focused new test file.

## Task 2: Baseline, activities and need progression

**Files:** new bootstrap modules in the selected next-version package; `backend/simulation/domain/v4/travel.py` and schedule/offerings seams only where needed; focused new `backend/tests/test_bootstrap.py`.

- [ ] Generate people, party rooms, staff, and a compact midnight baseline with prior sleep/meal evidence. Separate baseline facts from simulated events. Define deterministic random streams so one person's draw does not perturb unrelated people or outbreak randomness.
- [ ] Implement a sparse ordered event loop that schedules sleep/wake, meals, drinks, recreation, company, shifts, duties, check-in and bounded travel using role, preferences and needs. Shared activities have a single event and only eligible person-specific records. Resolve conflicts and avoid overlapping exclusive activities. Provide explicit off-grid states and do not fabricate routes.
- [ ] Apply needs from elapsed time and activity changes with precise, deterministic accumulation. Define rates, rounding and clamping in scenario configuration, preserve remainder across rate changes, and use the same calculation in bootstrap and live advancement. Apply activity benefits once, including partial progress. Avoid accidentally spending live hotel resources or fuel on baseline generation.
- [ ] Test a controlled sleep, breakfast, lunch and activity sequence, including a changed lunch time, interval partition equivalence, shared event provenance, exclusive-activity conflicts and independent random streams. Break and restore the covered behavior; run the focused tests.

## Task 3: Storm, wetness and 18:00 cutover

**Files:** bootstrap modules; next-version scenario and activity adapters; `backend/simulation/domain/v4/travel.py`, person-state and history seams as necessary; `backend/tests/test_timed_travel.py`, new bootstrap tests.

- [ ] Schedule storm exposure from 16:00 and varied returns by 18:00 for all people outside, including later-shift staff and guests not yet checked in. Preserve their party room and distinguish off-shift from away. Record sourced storm and road knowledge; road closure remains a scenario fact known only where sourced.
- [ ] Add a wet condition and contribution to discomfort, with recorded exposure and deterministic clearing by indoor drying or changing clothes. Make change/dry activities feasible when known and available. Define configurable initial timing and variation, without inventing an unsupported wetness scalar.
- [ ] At 18:00, resolve boundary events in stable order once, verify everyone is inside, then translate activity start, end, review and queued-work times into live elapsed coordinates. Preserve remaining duration, task progress, location, travel destination, needs, conditions and causal event links. Ensure one infected guest and do not give anyone hidden diagnosis.
- [ ] Cover 15:59:59, 16:00 and 18:00 exposures and arrivals; early arrival drying versus late wet arrival; staff off shift; guest party check-in; activity and corridor journey crossing the boundary; restart and next scheduled completion. Include a negative assertion for unseen road facts. Prove failures and run focused tests.

## Task 4: Grounded intention and activity selection

**Files:** next-version intention/offerings adapters, scenario, perception and simulation handlers; `backend/simulation/domain/v14/intentions.py`, `offerings.py`, `person_state.py`, `perception.py` as integration seams; `backend/tests/test_intentions.py`, `test_intention_lifecycle.py`, `test_6b_offerings.py` and focused new tests.

- [ ] Generate typed intention plus first-activity alternatives from known opportunities, needs, profile, duty and context. Include competing feasible alternatives, including continuation, where appropriate. Do not require a pre-existing random intention to expose a relevant rest or food offering. Suppress hide unless grounded in perceived danger; preserve previously agreed privacy and access checks.
- [ ] When Jev selects an offered pair, record its purpose and first step; carry it through travel, completion, failure, interruption and subsequent options. A closed or unavailable offering discovered on arrival creates personal evidence and a meaningful follow-up choice, not a retry loop. Keep current activities at handoff without waking everyone.
- [ ] Ensure frozen packet includes normalized values and their meanings, profile, duties, personal knowledge, recent activity, relationships, reason and actual offered choices. Never expose unknown availability, hidden infection or private facts. Keep request sizes and the existing provider contract in view.
- [ ] Test low and high hunger produce feasible alternative menus, tiredness makes known rest reachable, no danger omits hide, selected pairs create the correct durable intention, and a failed meal leads to a new grounded choice. Script Jev answers to prove which path ran; break behavior and restore before focused runs.

## Task 5: Need, duty and danger reviews

**Files:** next-version scheduler, activity and pressure adapters; `backend/simulation/domain/v4/schedule.py`, `travel.py`, `interruptions.py`; `backend/tests/test_v9_scheduler_boundaries.py` and focused new tests.

- [ ] Define configurable need review thresholds and stable scheduling semantics. Moderate need may wait for a suitable activity boundary, severe need may prompt earlier review, and observed credible danger can interrupt according to existing perception. Panic value changes alone must not wake a decision.
- [ ] Offer feasible choices including completing work, pausing for needs, seeking help or responding to danger. Preserve task progress and ownership under the staff-task contract. Record trigger, options, selection and outcome; after continuing, require changed circumstances, progress or a future review before asking again.
- [ ] Test mild versus severe hunger during work, danger from a personally observed source, unseen danger privacy, task pause and resume, no repeated same-time wakeup, and unchanged elapsed-time partition results. Break each covered behavior and restore, then run focused tests.

## Task 6: Reproducible evaluation and closeout

**Files:** `backend/simulation/management/commands/` for a bounded evaluation command or existing evaluation package; focused tests; `.agents/specs/hotel-bootstrap-and-grounded-intentions.md`, roadmap and ADR only if decisions change.

- [ ] Add an opt-in scripted multi-seed evaluation, excluded from the default test path, reporting seed/person for invariant failures and outliers, distributions of needs, activity, location and intention, bootstrap duration and history size. Do not encode unvalidated population targets as correctness tests. Run a practical sweep targeting hundreds of seeds; record actual count and limitations in the PR, not a committed test receipt.
- [ ] Inspect several complete histories, including shared activities, staff, late arrivals and unusual needs; compare history, state and choices. Run a short scripted live continuation with interruption and restart/replay. Explicitly check the current provider option and packet contract before a bounded real-Jev sample across different need levels; report variation and cost, not a guaranteed preference.
- [ ] Run focused backend tests for touched seams and appropriate API/UI tests if changed. Validate a new disposable run with current worker and browser, including 18:00 clock and relevant person state. Clear incompatible test runs if needed. Keep slow evaluations out of normal tests.
- [ ] Update checkboxes and roadmap, commit the implementation and any ADR changes, obtain a fresh independent review against the final head, resolve findings, then merge and fast-forward the main checkout under the user's established workflow.
