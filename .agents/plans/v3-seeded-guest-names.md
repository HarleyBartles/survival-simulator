# V3 Seeded Guest Names Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give first-hotel definition-18 guests reproducible full names and give every guest and staff member a reproducible individual 50/50 female/male gender draw while preserving identity and all other profile behavior.

**Architecture:** Use separate guest-name and person-gender stable seed purposes, independent of hunger, fatigue, thirst, recreation, and other profile draws. Draw gender individually for each guest and staff member; this is a seeded 50/50 probability for each person, not an exact-count split. Generate each guest full name with the matching Faker gender provider. Persist gender and name in the Person row for an in-house guest or in the frozen scheduled-arrival profile before arrival; arrival materialization copies those saved values. Persist seeded gender on staff Person rows while retaining their role-based names. Definition 18/ruleset v16 inherits definition-17 behavior, while older definitions keep their existing generic names and unspecified gender.

**Tech Stack:** Django, Faker 40.69.0, versioned first-hotel scenario manifest, `world.v3.seeded_draws.stable_integer`.

**Execution Strategy:** `manual` - the change is one coupled scenario-creation and scheduled-arrival persistence path with shared version gates; implement inline and obtain fresh exact-head review.

**Spec:** [ADR-0089](../../docs/decisions/0089-v3-seeded-guest-names.md)

## Global Constraints

- Guest codes remain identity; display names do not establish family, party, or room relationships.
- Female/male gender is drawn independently for each guest and staff code with seeded 50/50 probability. It does not alter role, eligibility, or behavior.
- Guest names are generated from the persisted gender draw. Names never infer gender.
- Generated guest names and gender are saved at Run creation and scheduled arrivals reuse the stored values after recovery.
- Name and gender draws use separate purpose-scoped deterministic seeds and do not alter other seeded profile values.
- Older definitions and explicitly supplied profiles may retain `unspecified` or `nonbinary` gender.
- Definitions 1-17 retain their existing names and behavior; no schema migration is expected.
- Parties and shared rooms remain out of scope.

## Review Focus

- Same seed and guest code must produce the same gender and name for an in-house guest and a scheduled arrival; verify saved materialization does not regenerate either value.
- Gender and name must not depend on calls or ordering from existing pressure-profile draws; compare seeded profiles across definitions 17 and 18 for the same seed.
- Definition 17 and earlier must retain current generic names and `unspecified` gender.
- Guest names must remain visible through existing run, UI, and decision projections without exposing pending guest profiles or changing identity keys.
- Names may be equal across different Runs, but avoid duplicate full names within one Run when deterministic candidate retries can resolve a collision.

### Task 1: Add the independent seeded-name generator and versioned definition

**Files:**
- Create: `world/v3/guest_names.py`
- Create: `world/v3/test_guest_names.py`
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Modify: scenario catalog and manifest tests

- [ ] Add failure-first tests for deterministic per-code gender and gender-matched names, stable code mapping, within-Run name uniqueness, and no change to existing seeded profiles.
- [ ] Run the tests before implementation and verify they fail because definition 18 and the seeded-name generator do not exist.
- [ ] Implement independent `gender_for` and `guest_names_for` draws in `world/v3/guest_names.py` using local seeded Faker instances and distinct stable draw purposes; resolve any same-Run duplicate with a purpose-scoped retry.
- [ ] Add first-hotel definition 18/ruleset v16 and extend the versioned capability predicates so definition 18 inherits definition-17 behavior without changing prior definitions.
- [ ] Run generator, catalog, manifest, and version-compatibility tests.

### Task 2: Persist guest names before arrival and preserve projections

**Files:**
- Modify: `world/v3/persistence.py`
- Test: `world/v3/test_guest_names.py`
- Test: `world/v3/tests.py` or focused scenario tests

- [ ] Test a one-guest in-house Run and a multi-guest Run with scheduled guests: same seed and guest code must resolve to the same stored gender and full name.
- [ ] Test that definition 18 stores gender and names in scheduled profiles and initial Person rows, uses binary gender for staff without changing their role-based names, and copies persisted scheduled values when a guest materializes after SQL/runtime reconstruction.
- [ ] Compare definition-17 and definition-18 profile values for the same seed and guest codes to prove gender and names do not shift hunger, fatigue, thirst, or recreation draws; retain definition-17 generic names and unspecified gender.
- [ ] Verify existing run/API projection and decision-packet name fields expose each present guest's stored name while pending arrival profiles stay private.
- [ ] Run focused creation, arrival, projection, and historical-definition tests.

### Task 3: Align decisions, roadmap, and integration

**Files:**
- Create: `docs/decisions/0089-v3-seeded-guest-names.md`
- Modify: `docs/decisions/README.md`
- Modify: `docs/decisions/0054-curated-versioned-scenario-definitions.md`
- Modify: `docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`

- [ ] Update the default first-hotel setup and API/configuration expectations to definition 18/ruleset v16; retain explicit support for definitions 1-17.
- [ ] Retire the completed staff-meal implementation plan from the prior slice and remove its roadmap link after confirming its accepted decision and delivered implementation are present in the merged base.
- [ ] Run focused Django tests, the repository-required full Django suite, frontend checks, Vitest, and tools pytest as required by the PR workflow.
- [ ] Obtain a fresh independent review of the exact final head, fix actionable findings, and repeat review and hosted checks for any changed head.
- [ ] Merge the PR only after all four required exact-head checks pass, fast-forward main, and verify no disposable Run or resource was created for this slice.

## Stop Conditions

- Stop if seeded gender or guest names require changing guest codes or any relationship/party inference.
- Stop if pending arrival names would become visible before the scheduled guest is materialized.
- Do not add a database field, shared-room allocation, party mechanics, or broader identity/profile generation framework for this slice.
