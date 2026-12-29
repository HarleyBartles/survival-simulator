# V3 Guest Recreation Pressure Growth Implementation Plan

> **For agentic workers:** Execute this capability plan task by task. Each step uses checkbox syntax for tracking.

**Goal:** Let a guest's voluntary assigned-room TV activity reduce boredom pressure that later grows again over committed awake time.

**Architecture:** Definition 12/ruleset v10 adds a seeded per-guest recreation growth rate and persisted exact remainder. The fenced Run runtime derives threshold deadlines from SQL state, excludes persisted sleep intervals from awake-time growth, and commits pressure, threshold history, clock, and command receipt atomically.

**Tech Stack:** Django, Python, MySQL-backed transaction tests, Run-owned SimPy runtime.

**Execution Strategy:** `manual` - growth, sleep overlap, durable snapshots, and scenario version gates are coupled and should be implemented and reviewed as one owner-controlled change.

**Spec:** [ADR-0083](../../docs/decisions/0083-v3-guest-recreation-pressure-growth.md)

## Global Constraints

- Keep recreation as provisional boredom pressure; use seeded per-guest growth from 0.04500 through 0.05500 per hour in 0.00001 steps.
- Apply growth only to committed awake time; sleep travel is awake and persisted sleeping intervals are excluded.
- Keep choices voluntary and preserve independent hunger, thirst, sleep, meal, water, and other eligible choices.
- Keep the implementation guest-only; staff recreation, reading, lounge TV, and group viewing remain out of scope.
- Preserve definition 11/ruleset v9 behavior; definition 12/ruleset v10 adds growth.
- Do not use repeated live Runs to target a choice frequency or claim population calibration.

## Review Focus

- Time partitioning and worker replacement must preserve the exact pressure and remainder without applying elapsed time twice.
- Sleep that overlaps a committed interval must contribute zero recreation growth, including a boundary that settles waking.
- A guest with eligible independent needs must retain those options when recreation becomes due.
- Definition 11 and definitions before TV must not acquire the new growth profile or threshold timer.
- A growth threshold crossing and its owner-scoped event must commit once with the simulation boundary.

---

### Task 1: Define versioned guest recreation pressure

**Files:**
- Create: `world/v3/recreation_pressure.py`
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Test: `world/v3/test_recreation_pressure.py`
- Test: `world/scenarios/tests/test_scenario_catalog.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`

**Interfaces:**
- `profile_for(seed: int, person_code: str) -> RecreationProfile` returns the stable seeded per-guest rate.
- `grow_recreation(value: Decimal, remainder: int, rate_per_hour: Decimal, awake_seconds: int) -> tuple[Decimal, int]` returns exact pressure and persisted remainder.
- `seconds_until_threshold(value: Decimal, remainder: int, rate_per_hour: Decimal, threshold: Decimal) -> int | None` returns the first integer awake second at threshold.
- `run_supports_first_hotel_guest_recreation_growth(run) -> bool` identifies only first-hotel definition 12/ruleset v10.

- [ ] **Step 1: Add failure-first profile and arithmetic tests** for same-seed/person stability, distinct person rates, rate bounds, exact partition equality, and first-second threshold crossing.
- [ ] **Step 2: Run the new focused tests and verify they fail** because the profile and exact arithmetic API do not exist.
- [ ] **Step 3: Implement the stable per-guest profile and integer-remainder arithmetic** using the existing v3 purpose-scoped deterministic draw convention and 360,000 remainder denominator.
- [ ] **Step 4: Add definition 12/ruleset v10** and carry current inherited first-hotel capabilities through the new version while preserving the definition 11/ruleset v9 gate.
- [ ] **Step 5: Run catalog and manifest tests** and verify definition 11 remains TV-enabled without growth while definition 12 enables both.

### Task 2: Persist awake-time growth and reconstruct its boundary

**Files:**
- Modify: `world/models.py`
- Create: generated `world/migrations/NNNN_person_recreation_growth.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/v3/runtime.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/recreation_pressure.py`
- Test: `world/v3/test_recreation_pressure.py`

**Interfaces:**
- Persist `Person.recreation_growth_per_hour` and `Person.recreation_growth_remainder` for supported guests.
- `next_guest_recreation_boundary(person, at: int) -> int | None` derives the pressure or deferral-review boundary from persisted person state.
- `sync_person_recreation_timers(runtime, run) -> None` replaces timers for eligible awake guests in supported Runs.

- [ ] **Step 1: Add failure-first persistence tests** for a guest crossing the threshold, no timer while asleep, awake-only elapsed time across a sleep overlap, and old-version exclusion.
- [ ] **Step 2: Run these tests and verify they fail** because the persisted profile and boundary do not yet exist.
- [ ] **Step 3: Add rate/remainder fields and bounded database constraints**, then generate the additive migration.
- [ ] **Step 4: Persist the seeded rate for in-house and scheduled guests** only in definition 12/ruleset v10.
- [ ] **Step 5: Add recreation timer projection** to the coherent SQL snapshot and Run runtime, derive exact threshold/defer deadlines, and exclude active sleepers.
- [ ] **Step 6: Add boundary growth** that subtracts overlap with persisted sleeping intervals, applies exact awake seconds, records a single owner-scoped threshold-crossing event, and commits state with the existing boundary transaction.
- [ ] **Step 7: Run focused arithmetic, model, and boundary tests** and verify partitioned awake intervals equal one combined interval.

### Task 3: Preserve voluntary choice and worker recovery

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/persistence.py`
- Test: `world/v3/test_recreation_pressure.py`
- Test: `world/v3/tests.py`

**Interfaces:**
- Existing TV episode lifecycle remains the sole activity effect owner; completed TV retains its current typed duration and effect.
- Recreation eligibility uses effective pressure and the existing voluntary TV/defer options.

- [ ] **Step 1: Add a failure-first worker-replacement test** that commits part of an awake interval, reconstructs the runtime, and reaches the same exact threshold without duplicate growth or duplicate owner event.
- [ ] **Step 2: Add a sleep-overlap wake-boundary test** that proves recreation does not grow while asleep and resumes from the saved pressure/remainder after waking.
- [ ] **Step 3: Add a competing-choice test** that keeps eligible hunger, thirst, sleep, meal, and water choices available alongside TV when their own prerequisites are met.
- [ ] **Step 4: Run the tests and verify each fails** when its relevant timer, sleep-overlap subtraction, or recreation eligibility path is disabled.
- [ ] **Step 5: Wire timer synchronization into choice resolution and boundary completion** so sleep start suppresses a recreation deadline and wake completion restores the derived awake deadline.
- [ ] **Step 6: Run focused recreation, sleep, worker, and choice tests**, then run the full repository-required Django checks.

### Task 4: Align durable decisions and roadmap disposition

**Files:**
- Modify: `docs/decisions/0083-v3-guest-recreation-pressure-growth.md`
- Modify: `docs/decisions/README.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Remove: `.agents/plans/v3-tv-choice-worker-reachability.md`
- Remove: `.agents/plans/v3-housekeeper-single-active-visit.md`

- [ ] **Step 1: Verify the predecessor TV/housekeeping plans are fully delivered** by merged PRs #423 and #424 and that their durable behavior is already in ADR-0081, the feature map, and the Stage 5 roadmap.
- [ ] **Step 2: Update ADR index and roadmap/feature-map disposition** to identify definition 12/ruleset v10 growth as in progress, with its provisional rate and no calibration claim.
- [ ] **Step 3: Retire the completed predecessor plans** and remove their stale inbound links only after the promoted decisions and evidence are present on this branch.
- [ ] **Step 4: Review the final implementation against ADR-0060, ADR-0081, and ADR-0083**, run independent exact-head review and required checks, then integrate the PR and fast-forward the main checkout.

## Stop Conditions

- Stop if a correct awake-time interval cannot be derived from persisted sleep episode boundaries under the existing Run-first transaction protocol.
- Stop if adding growth would require staff recreation policy, mandatory viewing, a new setting, lounge/group behavior, or fabricated calibration evidence.
- Stop if definition 11 behavior cannot remain unchanged with the existing persisted manifest and ruleset identity.
