# V3 Seeded Thirst and Meal Hydration Implementation Plan

> **For agentic workers:** Use the native, session-owner execution lane: implement the coupled tasks in this plan in this session, then obtain a fresh independent whole-branch review.

**Goal:** Give new first-hotel Runs seeded personal thirst rates and tolerances, and clear thirst only when a standard meal is completed and consumed.

**Architecture:** First-hotel definition 14/ruleset v12 adds a persisted `thirst_tolerance`, a stable per-person thirst profile and a small initial-thirst draw. Existing committed-time accrual, water journeys and meal order lifecycle remain authoritative; the saved eating boundary atomically applies hunger relief and meal hydration.

**Tech Stack:** Django ORM and forward migration, shared deterministic SHA-256 draws in `world/v3/seeded_draws.py`, decimal pressure state with an integer fractional remainder, Run-owned SimPy deadlines, v3 scenario manifest and existing restaurant settlement.

**Execution Strategy:** `manual` - profile seeding, timer projection, choice admission and meal completion share persisted person and Run state and need coordinated tests.

**Spec:** [ADR-0085](../../docs/decisions/0085-v3-seeded-thirst-profile-and-meal-hydration.md)

## Global Constraints

- Only first-hotel definition 14/ruleset v12 receives the new rate, tolerance, initial-thirst and meal-drink semantics; definitions 2-13 preserve saved behavior.
- Rates, tolerances, initial values and the 3-4 daily drink range are provisional exploratory inputs, not calibrated facts or quotas. Do not force choices.
- Hunger ranges and effects, standalone water duration/effect, meal duration settings, staff-duty rules and meal service windows remain unchanged.
- Thirst grows during sleep; ordinary thirst thresholds do not wake sleepers. Urgent interruption, wake-water-return-to-sleep behavior and environmental thirst causes are deferred.
- Do not claim population frequencies or calibration from deterministic tests or one bounded Run.
- Preserve root `manager-queue.md`, the configured root MCP target and historical Run behavior.

## Review Focus

- Splitting committed time into different boundary intervals preserves exact thirst pressure and remainder for each seeded rate; the first threshold boundary uses the same personal tolerance exposed in the packet.
- All guest, scheduled-arrival and staff creation paths persist the same deterministic profile contract without changing unrelated profile draws.
- A sleeping person accumulates thirst across the saved sleep interval but receives no thirst wake timer; the next ordinary decision is available after sleep completes.
- Meal choice and eating start leave thirst unchanged; only exact-deadline consumption clears it, and rollback or worker replacement cannot duplicate the hydration outcome.
- Definitions 2-13 and unversioned/legacy Runs retain their fixed thirst profile and meal outcomes.

---

### Task 1: Version and seed the personal thirst profile

**Files:** `world/v3/seeded_draws.py`, `world/v3/thirst.py`, existing hunger/sleep/recreation profile consumers, `world/v3/persistence.py`, `world/models.py`, generated migration `0119`, `world/scenarios/catalog.py`, `world/scenarios/manifest.py`, scenario manifest tests, and focused v3 thirst tests.

**Interfaces:** Add `ThirstProfile(growth_per_hour, tolerance, initial_thirst)` and a stable `profile_for(seed, person_code, occurrence)` in `world/v3/thirst.py`. Add nullable `Person.thirst_tolerance`. Add exact manifest predicates for definition 14/ruleset v12 thirst profiles and meal hydration. The profile draws use independent purposes and the exact ranges in ADR-0085. Guests, including scheduled arrivals, use `initial-guest`; staff use `initial-staff`, matching existing pressure profile conventions.

- [x] Write failing tests for profile reproducibility, distinct people, all three value ranges, seeded initial thirst, and definition-14-only gating.
- [x] Prove the profile test fails before implementing the profile helper; targeted meal-hydration mutation also fails at the consumed-meal assertion and was restored.
- [x] Add definition 14 as the current first-hotel setup default and map it to ruleset v12 while preserving all inherited definition-13 capabilities.
- [x] Add nullable tolerance and a forward migration that allows the historical fixed 0.06000 rate plus the new 0.03500-0.04500 band; retain the fractional-remainder range.
- [x] Persist guest, scheduled-arrival and staff profiles for definition 14. Keep definitions 2-13 at 0.06000, 0.250 and their current starting state.
- [x] Run scenario, profile and migration tests, including an unchanged old-definition case.

### Task 2: Use personal thirst rate and tolerance in exact timing and choices

**Files:** `world/v3/thirst.py`, `world/v3/persistence.py`, `world/v3/choices.py`, and focused thirst/choice tests.

**Interfaces:** `grow_thirst` and `seconds_until_threshold` accept an explicit growth rate and threshold while preserving existing defaults for older callers. A single helper returns the person's persisted tolerance or the legacy 0.250 fallback. Timer derivation, packet pressure definitions, option eligibility and locked admission all use those same values.

- [x] Add failure-first tests for interval-partition invariance at multiple seeded rates, exact first-second threshold crossings for different tolerances, saturation and negative elapsed time.
- [x] Add packet and admission tests showing one person can be eligible while another is below their own tolerance; verify the packet reports that person's threshold and rate.
- [x] Update committed-time accrual to pass each saved rate. Keep growth active during sleep while suppressing the sleep owner's thirst timer.
- [x] Add a definition-14 sleep case that crosses thirst tolerance during sleep, settles the original sleep deadline from persisted state, and offers an ordinary thirst choice only after wake.
- [x] Run focused thirst, sleep, water and scenario tests.

### Task 3: Apply meal hydration only with consumed-meal completion

**Files:** `world/v3/restaurant.py`, `world/v3/choices.py`, focused meal-hydration tests, and existing meal boundary/recovery tests.

**Interfaces:** Add `apply_completed_meal_effects(run, diner) -> None` to apply unchanged hunger relief and definition-14 meal hydration to the already locked diner. Call it from timed `settle_eating` and the existing immediate-completion path. A definition-14 `v3.restaurant.meal_consumed` event includes a non-sensitive `meal_drink_included` marker.

- [x] Add failure-first tests that meal ordering and eating start do not clear thirst; the saved eating deadline clears thirst and remainder exactly once with hunger relief.
- [x] Verify unseated, discarded and otherwise unconsumed orders do not hydrate, and earlier definitions keep existing meal outcomes.
- [x] Inject a failure after state calculation/event append and prove the person and order both roll back; retry the original due transition and verify one consumed meal and one hydration effect.
- [x] Extend replacement-worker recovery coverage to confirm the saved eating deadline applies meal hydration exactly once after reload.
- [x] Cover both a guest diner and a staff diner without changing shift-duty or return-travel semantics.
- [x] Run focused restaurant, staff-meal, thirst, sleep and recovery tests.

### Task 4: Update durable records, verify and integrate

**Files:** ADR-0085 and its index/amendment links, `.agents/roadmaps/version-three/roadmap.md`, `.agents/roadmaps/version-two/feature-map.md`, and completed predecessor plan/link cleanup.

- [x] Update the v3 thirst, meal, sleep and scenario-definition dispositions to match code, and retain the exploratory/non-calibration limitation.
- [x] At this successor slice's first substantive commit, retire the completed voluntary-reading, recreation-water-exclusivity and current-ruleset timed-eating plans after verifying their merged code and promoted contracts; remove their inbound roadmap links.
- [x] Run focused coverage, Django system checks, migration-state checks and the full Django suite with `--parallel 4`.
- [ ] Optionally make one bounded one-day System One mechanics observation within an explicit provider-submission and fallback budget. Do not force a water or meal choice; distinguish no eligible opportunity from an unchosen option, and do not treat the 3-4 exploration range as a pass/fail quota.
- [ ] Export only useful bounded persisted evidence, verify it, and clear disposable Runs through `clear_simulation_runs` after confirming the exact target and no required recovery state.
- [ ] Obtain fresh independent exact-head review, pass all four required hosted checks, merge and fast-forward main, then verify root MCP target/schema and Run inventory.

## Stop Conditions

- Stop if the definition-14 profile cannot be separated from old saved behavior through the persisted manifest/ruleset.
- Stop if meal hydration cannot be committed atomically with the existing meal-consumed outcome, or if an unconsumed order receives a drink.
- Stop if the new thirst boundary introduces a wake path during sleep or changes hunger, staff-duty, meal-window or recreation behavior outside the stated scope.
- Do not add urgent-need interruption, hot-kitchen/environmental causes, or extra meal/drink choices in this slice.
