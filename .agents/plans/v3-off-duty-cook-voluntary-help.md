# V3 Off-Duty Cook Help and Meal Timing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish voluntary off-duty cook help for real seated orders and add run-scoped meal preparation and eating timers with defaults of 300 and 600 simulated seconds.

**Architecture:** Reuse the existing typed staff-work, Run-lock, restaurant order, Run-owned SimPy, and SQL recovery paths. The cook and timed-eating implementation entered main with first-hotel definition 6 and `v3.declared_hotel.v4`; current definition 7 and `v3.declared_hotel.v5` retain those mechanics. Off-duty cook help remains version-gated to supported v2 and v3 rulesets, while v1 behavior is unchanged. Persist the selected preparation and eating durations in the Run and its effective configuration. A new order enters a durable `EATING` state when its owner chooses to eat, holds its table until the saved due time, and applies hunger relief exactly once at that boundary. Existing Runs with no eating duration retain immediate consumption.

**Tech Stack:** Django, MySQL, Pydantic decision packets, existing v3 restaurant and Run worker, SimPy timers, React setup UI, typed staff-work contracts, and scenario ruleset identity.

**Execution Strategy:** `executing-plans` - the cook choice, order lifecycle, snapshot, and worker boundary share Run-first transaction and recovery contracts, so implement and verify them as one integrated change.

**Spec:** [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md), [ADR-0068](../../docs/decisions/0068-v3-voluntary-staff-meals.md), [ADR-0073](../../docs/decisions/0073-v3-daily-meal-service-windows.md), and [ADR-0075](../../docs/decisions/0075-v3-run-scoped-meal-durations-and-timed-eating.md).

## Global Constraints

- On-shift due work remains scheduled duty; off-duty work is voluntary and does not count as scheduled coverage.
- Work is offered only for a real seated order to a qualified cook physically present in the kitchen.
- A cook remains free to choose existing pressure-backed personal actions; employment alone never forces work.
- A decline is durable for that cook and that order, and does not suppress another cook or that cook's later scheduled-duty eligibility.
- New Run defaults are `meal_preparation_seconds=300` and `meal_eating_seconds=600`; both are positive, run-scoped sandbox inputs saved in SQL and `v3_configuration.effective_settings`.
- Existing Run records and ruleset behavior are not rewritten. V1 and v2 Runs retain their saved behavior; definition-6 and definition-7 first-hotel Runs retain the v3 cook and timed-eating mechanics, with definition 7 current.
- Hunger relief happens at the saved eating deadline, not when the person begins eating. A person in `EATING` retains their table and receives no new choice until eating settles.
- Accepted preparation and eating deadlines survive worker replacement without reset or duplicate outcomes.

## Review Focus

- Historical v1 and v2 Runs must not gain timed eating or silently receive new default settings.
- A v3 Run must expose both defaults and persist the actual submitted settings at its top-level SQL fields and in its effective configuration.
- Eating must not reduce hunger early, release a table early, or make the same diner eligible for another choice while the eating timer is active.
- At the exact eating deadline, one completion event applies hunger relief once, releases the table, and allows any FIFO waiter to claim it.
- The Run-locked boundary settles due eating before producing choices at the same simulation time; a newly freed table is offered only after the completed meal transition.
- Worker replacement during eating must restore the original absolute deadline and settle the meal once.
- EATING diners are ineligible for personal, work, and meal-service-wait choices; hunger timers stay suspended for the whole phase.
- Off-duty cook declines and acceptances must retain their current ruleset, ownership, same-time handoff, and recovery contracts.

---

### Task 1: Pin cook volunteering and persist per-order declines

**Files:** `world/v3/persistence.py`, `world/scenarios/manifest.py`, `world/models.py`, migration 0109, `world/v3/tests.py`, `world/scenarios/tests/test_scenario_manifest.py`.

**Interfaces:** `run_supports_off_duty_cook_volunteer(run) -> bool` is true for v2 and v3 first-hotel Run rulesets and false for v1. `V3CookWorkDeferral` links one order, one cook, one choice, and `deferred_at`, with one SQL-enforced row per order/cook pair.

- [x] Add ruleset and SQL uniqueness tests.
- [x] Pin the initial cook-volunteer Runs to v2; the timed-eating continuation advances new Runs to v3 and retains v2 cook eligibility.
- [x] Persist a cook's per-order decline and retain the choice link.
- [x] Run focused manifest, model, and persistence tests.

### Task 2: Freeze voluntary cook choices with personal alternatives

**Files:** `world/v3/choices.py`, `world/v3/worker.py`, `world/codex.py`, `world/v3/tests.py`, `world/v3/test_staff_meals.py`.

**Interfaces:** The cook commitment resolver returns `SHIFT_DUTY`, `VOLUNTARY`, or no eligibility based on ruleset, schedule, location, active journey, and actual seated demand. A v2 or v3 off-duty volunteer packet contains acceptance and per-order decline options; eligible personal pressure choices remain in the same frozen packet.

- [x] Cover no demand, wrong location, active journey, prior decline, duty classification, volunteer classification, and a due personal choice beside volunteer work.
- [x] Prove the v1 negative case and v2 positive case with the same demand.
- [x] Route frozen typed options through the existing personal or cook choice application path.
- [x] Run focused choice and worker tests.

### Task 3: Apply cook acceptance and decline atomically

**Files:** `world/v3/choices.py`, `world/v3/restaurant.py`, `world/v3/tests.py`.

**Interfaces:** `apply_cook_choice` revalidates Run revision, ruleset, duty commitment, kitchen presence, order state, and the cook/order decline record under the Run lock. Acceptance starts one choice-linked preparation. Decline writes one durable row and causal event while leaving the order available.

- [x] Cover stale acceptance, voluntary acceptance, duplicate decline, and next-cook availability.
- [x] Keep decline and acceptance changes in the existing Run-locked transaction.
- [x] Run focused atomicity and event tests.

### Task 4: Reconsider work and recover accepted preparation

**Files:** `world/v3/choices.py`, `world/v3/worker.py`, `world/v3/persistence.py`, `world/v3/tests.py`.

**Interfaces:** Worker selection offers scheduled cooks first, then eligible volunteers with undeferred seated orders. New orders restore eligibility. If nobody can work now, the next relevant cook shift start remains a durable boundary. Accepted preparation retains its original `preparation_due_at`.

- [x] Cover same-time handoff after decline, no same-order re-prompt, new-order eligibility, shift-boundary reconsideration, and worker replacement during accepted preparation.
- [x] Preserve one preparation outcome and its original deadline after reconstruction.
- [x] Run focused worker/runtime recovery tests.

### Task 5: Add run-scoped defaults and timed eating

**Files:** `world/v3/hotel.py`, `world/models.py`, new migration after 0109, `world/scenarios/manifest.py`, `world/v3/persistence.py`, `world/v3/restaurant.py`, `world/v3/choices.py`, `world/v3/worker.py`, `world/v3/restaurant_runtime.py`, `world/v3/projections.py`, `world/v3/hunger.py`, `world/v3/meal_service_wait.py`, `world/mcp/server.py`, `frontend/src/app/simulationApi.ts`, `frontend/src/app/simulationTypes.ts`, `frontend/src/App.tsx`, `frontend/src/pages/SimulationPage.tsx`, relevant unit tests, and `frontend/src` tests.

**Interfaces:** `HotelSettings` adds positive integer `meal_eating_seconds` and changes the new-Run preparation default to 300 seconds. Setup exposes both settings with defaults 300 and 600 seconds and the persisted integer range 1 through 32767, matching `PositiveSmallIntegerField`. `Run` stores `meal_eating_seconds` with a legacy default of zero. Current first-hotel Runs pin definition 6 and `v3.declared_hotel.v4`, persist both selected settings, and use the existing off-duty cook rule. Add `V3RestaurantOrder.Status.EATING` and nullable `eating_due_at`, constrained consistently with active and historical order states. Choosing a ready meal starts timed eating for v3 Runs with a positive saved eating duration; legacy v1 and v2 Runs retain their immediate path. At the deadline, one Run-locked settle operation records consumption, applies hunger relief, releases the table, offers the table to the FIFO waiter, and begins the existing staff return journey when needed. Due eating settles before any choice generation at that same simulated time.

- [x] Write failing tests for the new setup defaults, caller-selected overrides, SQL/effective-setting persistence, v3 ruleset, v1 immediate behavior, v2 immediate behavior, migration preserving old rows at zero, and invalid or unsupported settings.
- [x] Write failing lifecycle tests for eating start, no early hunger relief or table release, exact due-time completion before same-time choice generation, one event after retry/rebuild, staff return after completion, FIFO waiter allocation after completion, and no personal/work/meal-wait choice while eating.
- [x] Write a failing worker-replacement test proving the saved `eating_due_at` is restored without changing the deadline.
- [x] Add the Run field, order status/deadline, DB lifecycle constraints and a forward migration. Keep old rows at zero eating seconds and do not update Run 1.
- [x] Add setup/API/MCP and frontend controls for the two positive per-Run settings, defaulting to 300 and 600 seconds.
- [x] Implement timed eating as a durable restaurant-order phase; keep the table claimed through eating and apply hunger relief only at settlement.
- [x] Audit every shared EATING consumer: snapshot timer projection, next-boundary scheduling, exact-boundary settlement order, person/run projections, table occupancy, order unresolved counts, cook/waiter allocation, meal-window closure, hunger suspension, meal-service-wait eligibility, and terminal transitions. Enforce valid `eating_due_at` nullability and keep historical zero-duration consumption immediate.
- [x] Extend `run_supports_off_duty_cook_volunteer` to v3 while retaining the v1 negative case.
- [x] Run the focused backend and frontend tests.

### Task 6: Promote and validate the capability

**Files:** `docs/decisions/0075-v3-run-scoped-meal-durations-and-timed-eating.md`, `docs/decisions/README.md`, `docs/v3/first-hotel-invariants.md`, `.agents/roadmaps/version-three/roadmap.md`, this plan, and the relevant backend/frontend test files.

- [x] Record the accepted run-scoped duration and historical compatibility contract in ADR-0075; update the ADR index.
- [x] Update first-hotel invariants and stage 6 roadmap scope without claiming calibration from the chosen defaults.
- [x] Prove the new timing tests fail when hunger relief is moved to eating start and when the eating timer is omitted from recovery; restore and rerun them.
- [x] Verify migrations with `python tools/run.py worktree-python -- manage.py makemigrations --check --dry-run`.
- [x] Run focused tests, Django's complete suite with four workers, Tools pytest, frontend lint/build, and Vitest where affected.
- [x] Add typed MCP `resolve_run` command submission so an agent can resolve the API-reported owner-choice boundary through the Run's configured provider without supplying an option; use durable command idempotency and status receipts.
- [x] Keep ready-meal command receipts phase-specific: report `eating_order_id` when a timed meal starts, and reserve `consumed_order_id` for immediate consumption.
- [x] Create a bounded scripted Run with the new defaults; preserve Run 1 and inspect accepted preparation, timed eating, the saved deadline, and worker replacement. Run 19 confirms 300-second preparation and 600-second eating, with cook-001 explicitly recorded as `shift_duty`; after the app and dispatcher restart, the replacement settled exactly one consumption at the original 07:15 deadline.
- [ ] Observe an off-duty cook accepting real seated demand when no eligible scheduled cook can take the work. Run 20 reached lunch and produced one seated order; cook-001 accepted it as `shift_duty`. Run 21 was saved with `provider=system_one`, seed 2026122603, and the default meal settings. It advanced from 17:30 through next-day 07:53:07 and produced 11 seated breakfast orders between 07:00 and 07:47:17; cook-001 accepted all 11 as `shift_duty`. Four orders were accepted together at 07:00, preparations settled at 07:05, eating began with 07:15 deadlines, and all four were consumed at 07:15. Run 22 was saved with `provider=system_one`, seed 2026122701, and the 300/600-second defaults. It advanced from 18:00 through next-day 07:15:05. Guest 8's dinner order was accepted by cook-003 as `shift_duty` at 21:57:30, preparation settled at 22:02:30, and the meal was consumed at its 22:12:30 deadline. By 07:15, four breakfast orders had been accepted by cook-001 as `shift_duty` (two at 07:00 and two at 07:15). Run 22 did not observe voluntary acceptance. Run 26 (`provider=system_one`, seed 2026122705) advanced from 17:00 through 22:00:04 with two seated dinner orders accepted by cook-003 as `shift_duty`; its latest scheduled-duty dinner sample did not observe voluntary acceptance. Runs 27 and 32-33 added seated meal demand but every observed order was again accepted by a scheduled cook. In Run 27, cook-003 accepted cook-004's seated staff meal as `shift_duty`; Run 32's guest order and both Run 33 guest orders were also accepted by cook-003 as `shift_duty`. Run 33 retained the 300-second preparation and 600-second eating deadlines. Runs 28-31 did not add an off-duty cook acceptance observation. Run 39 (`provider=system_one`, seed 2026154533, 12 guests, four cooks) advanced from 16:00 to 22:56:27 and recorded seven guest and two staff seated meal orders. All nine were accepted as `shift_duty`; the latest was accepted at 21:14:49. Run 39 did not observe voluntary acceptance. Run 40 (`provider=system_one`, seed 2026154534, 12 guests, four cooks) advanced from 16:00 to 22:03:37. It recorded three guest and one staff seated meal orders, all accepted as `shift_duty`. At 20:10, all four cooks started five-second local-water journeys while no seated order was waiting. Run 40 did not observe voluntary acceptance. No live Run has observed an off-duty cook accepting real demand; deterministic tests remain the evidence for the off-duty path.
- [x] Complete the implementation review and integration checks. PR #390 merged the implementation after all four hosted contexts passed; the live off-duty acceptance observation remains open.

**Stop conditions:** Stop if timed eating cannot use the existing Run-locked restaurant-order and worker boundary without an unfenced path, if existing Run behavior cannot remain unchanged, if Run 1 would need to be rewritten or deleted, or if a person's existing eligible choices cannot be preserved while eating.
