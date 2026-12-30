# V3 Staff Meal Opportunities Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a staff member voluntarily consider a standard meal before hunger is due at their own eligible break or off-shift personal decision boundary.

**Architecture:** Version the behavior as first-hotel definition 17/ruleset v15. Seed each staff member's saved meal schedule as owner-scoped evidence; use existing personal-choice packets and restaurant order lifecycle, with durable per-person/per-window consideration inferred from applied choice history. Schedule only existing break-start and shift-end duty boundaries that land inside an open meal window, while allowing other existing personal choice boundaries during an open window to include the meal option.

**Tech Stack:** Django, typed v3 decision packets, versioned scenario manifest, persisted Evidence and V3ChoiceRequest, Run-owned SimPy boundaries.

**Execution Strategy:** `manual` - the work is tightly coupled across staff choice, schedule boundary, persistence and versioned scenario code; implement inline, then get fresh exact-head independent review.

**Spec:** [ADR-0088](../../docs/decisions/0088-v3-staff-pre-hunger-meal-opportunities.md)

## Global Constraints

- Existing definitions 1-16 and their saved behavior remain unchanged.
- The saved Run meal windows and owner-scoped schedule evidence are authoritative.
- Meals remain voluntary and use the existing restaurant journey, with service, duty, access and route revalidated at acceptance.
- Demand-backed obligations and accepted work, travel, sleep, eating and water journeys are not interrupted.
- Do not expose another person's private state or schedule knowledge.

## Review Focus

- Definition 16 and earlier must not seed hours to all staff or expose pre-hunger offers; test historical behavior.
- Break start and shift end are inclusive duty transitions; only boundaries within a known open meal window may trigger this opportunity.
- Declining or choosing another intention must not repeat the offer during that service window after a worker restart.
- A stale frozen offer must fail if staff eligibility or meal service is no longer valid; the existing route check must still reject an unreachable restaurant.
- Staff schedule evidence and meal window context must be visible only to the staff decision owner.

### Task 1: Pin versioned schedule knowledge and duty-boundary behavior

**Files:**
- Create: `world/v3/test_staff_meal_opportunities.py`
- Modify: `world/scenarios/catalog.py`
- Modify: `world/v3/persistence.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/choices.py`
- Modify: `world/codex.py`

- [x] Write tests for definition 17/ruleset v15 seeding meal hours to each staff owner, definition 16 retaining receptionist-only staff knowledge, and a staff packet containing only its owner's meal schedule.
- [x] Write tests for a below-tolerance staff member at an eligible break/off-shift boundary during a known open service window, and the absence of an opportunity on shift, during active work or when service is closed.
- [x] Run those tests before implementation and confirm they fail because v17 and the opportunity boundary do not exist.
- [x] Add definition 17/ruleset v15, scenario-support predicates, and the staff meal packet contract version; keep definition 16 behavior unchanged.
- [x] Seed owner-scoped schedule evidence for all staff only for definition 17; expose that staff member's saved meal windows and relevant schedule evidence in their frozen packet.
- [x] Add a durable per-person/per-window staff opportunity check and the next eligible break-start/shift-end boundary to the existing worker boundary selection.
- [x] Run the focused test module and confirm pass.

### Task 2: Add voluntary meal selection, decline and acceptance validation

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/codex.py`
- Test: `world/v3/test_staff_meal_opportunities.py`

- [x] Test a pre-hunger packet with a standard meal and typed pass option, and verify selecting another intention or passing suppresses another offer in that service window after SQL reconstruction.
- [x] Test offer invalidation after service closes or staff eligibility changes; test current route validation blocks an unreachable restaurant.
- [x] Add the staff-only opportunity path at existing eligible personal decision boundaries, without adding a hunger deferral before hunger is due.
- [x] Reuse the shared typed meal pass outcome while validating staff role, schedule knowledge, eligible duty, open service window and unchanged restaurant journey prerequisites.
- [x] Run staff meal, guest meal, meal-window and worker-recovery tests.

### Task 3: Record the durable decision and verify integration

**Files:**
- Modify: `docs/decisions/0088-v3-staff-pre-hunger-meal-opportunities.md`
- Modify: `docs/decisions/0068-v3-voluntary-staff-meals.md`
- Modify: `docs/decisions/README.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `world/scenarios/tests/test_scenario_manifest.py`
- Modify: `world/v3/tests.py`
- Modify: `world/runs/tests/test_run_configuration_api.py`

- [x] Update current scenario defaults and creation validation to definition 17/ruleset v15; retain explicit creation support and behavior for prior definitions.
- [x] Run meaningful focused Django tests and required project validation.
- [ ] Complete fresh exact-head independent review, resolve findings, and repeat review after any fixes.
- [ ] Open the PR and merge only after exact-head hosted checks are green; fast-forward the main checkout.
- [ ] Verify no disposable Run or resource remains from this work.

## Stop Conditions

- Stop and investigate if correct staff eligibility would require changing demand-backed work, accepted operation, guest, or historical Run behavior.
- Do not add automatic meal acceptance, service-opening broadcasts, hunger-profile recalibration, or new meal mechanics.
