# V3 Seeded Staff Names Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Give first-hotel staff reproducible gender-matched display names while preserving their stable codes, typed job titles, seeded profiles, and existing guest names.

**Architecture:** Reuse a neutral deterministic person-name seam in `world.v3.guest_names`, keyed by Run seed, stable person code, persisted gender, and a staff-name purpose. First-hotel definition 19/ruleset v17 stores names directly in the existing `Person.name` column; definition 18 and earlier keep their existing names. Existing typed staff job definitions continue to supply titles and departments independently of display names.

**Tech Stack:** Django, Faker 40.69.0, versioned first-hotel scenario manifest, `world.v3.seeded_draws.stable_integer`.

**Execution Strategy:** `manual` - one shared name-generation seam and one coupled first-hotel persistence/version path; implement in this session and obtain one fresh exact-head review.

**Spec:** [ADR-0090](../../docs/decisions/0090-v3-seeded-staff-names.md)

## Global Constraints

- Stable person codes remain identity keys; display names do not imply family, party, room sharing, or relationships.
- Staff full names use the existing seeded gender and do not infer or change gender.
- Staff name draws use a staff-specific purpose and do not alter guest names or any hunger, fatigue, thirst, recreation, or other seeded profile.
- Existing definitions 1-18 and persisted Runs retain their current staff names and behavior.
- Definition 19 stores the staff display name in `Person.name`; typed job catalog titles and departments remain separate and visible.
- No database migration, new identity field, parties, shared rooms, or staff recreation.

## Review Focus

- The same Run seed and staff code produce the same name regardless of creation order or worker recovery.
- The new definition leaves every non-name guest and staff profile value unchanged from definition 18, and guest names remain byte-for-byte the same.
- Definitions 1-18 continue to use their historical role-based staff names.
- API, UI, and frozen staff decision projections show the new name alongside the catalog-derived job title.
- Invalid or unspecified gender inputs do not silently infer an identity from the generated name.

### Task 1: Extract a neutral seeded person-name seam

**Files:**
- Modify: `world/v3/guest_names.py`
- Test: `world/v3/test_guest_names.py`

- [ ] Add a failure-first test for deterministic names from explicit `(person_code, gender)` inputs, independent of input order, using a purpose distinct from the existing guest-name purpose.
- [ ] Verify the new test fails when the shared helper is absent and when the helper ignores its seeded gender or purpose input.
- [ ] Refactor guest and staff generation to use the shared seam while preserving existing `guest_names_for` outputs and collision behavior for every seed.
- [ ] Run focused seeded-name tests and compare representative definition-18 guest names before and after the refactor.

### Task 2: Version and persist definition-19 staff names

**Files:**
- Modify: `world/scenarios/catalog.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/persistence.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`
- Test: `world/v3/test_guest_names.py`

- [ ] Add a failing scenario test requiring new public first-hotel Runs to pin definition 19/ruleset v17 and historical definitions to remain unchanged.
- [ ] Add failure-first creation tests for seeded staff names, stable person-code mapping, retained gender, old role-based names before definition 19, and complete non-name profile equality between definitions 18 and 19.
- [ ] Generate names for all persisted first-hotel staff codes using their existing seeded gender and a staff-specific purpose; save them in `Person.name` only for definition 19.
- [ ] Extend capability predicates so definition 19 inherits the definition-18 hotel capabilities without changing older definition behavior.
- [ ] Run focused scenario, creation, and manifest compatibility tests.

### Task 3: Verify API, UI, decision, and recovery projections

**Files:**
- Test: `world/v3/test_guest_names.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`
- Test: `world/v3/test_staff_meal_opportunities.py`
- Inspect: `frontend/src/pages/SimulationPage.tsx` and `frontend/src/features/simulation/HotelMap.tsx`

- [ ] Verify Run and person detail API projections expose the saved staff name with the existing typed job title and department.
- [ ] Verify a frozen owner-scoped staff packet contains the saved name and catalog title without changing code identity or unrelated packet state.
- [ ] Reconstruct/read the persisted Run through the supported worker recovery path and verify staff names remain unchanged and no generator runs during recovery.
- [ ] Run the relevant Django and frontend contract checks.

### Task 4: Record the decision and close the prior slice

**Files:**
- Create: `docs/decisions/0090-v3-seeded-staff-names.md`
- Modify: `docs/decisions/README.md`
- Modify: `docs/decisions/0054-curated-versioned-scenario-definitions.md`
- Modify: `docs/decisions/0089-v3-seeded-guest-names.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Delete: `.agents/plans/v3-seeded-guest-names.md`

- [ ] Add ADR-0090 as an amendment to ADR-0089 and ADR-0054; keep ADR-0089's historical decision text intact.
- [ ] Update the v3 roadmap and scenario feature disposition for definition 19/ruleset v17.
- [ ] Retire the fully delivered guest-name plan in this first substantive successor slice; it remains present in merged main through PR #440, and its durable contract is recorded by ADR-0089.
- [ ] Run plan/ADR link validation, `git diff --check`, and the relevant catalog and manifest tests.

## Stop Conditions

- Stop if preserving the definition-18 guest names or pressure profiles would require changing existing seeded draws.
- Stop if names would replace typed job titles, person codes, or profile identity.
- Do not change historic definition behavior, add schema, or implement parties, shared rooms, or staff recreation.
