# Stage 7a.3a Demand-Driven Meal Fulfilment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single daily kitchen task with a durable, demand-driven breakfast/lunch/dinner service loop that serves guests in the restaurant and on-shift staff in the staff room during their own break windows.

**Architecture:** MySQL is authoritative for typed meal requests, bounded production batches, task ownership, activities and outcomes. Existing shared staff tasks let cooks choose production work. SimPy remains the disposable logical-time and concurrent-capacity engine, reconstructed from durable orders and activities at each boundary. Each batch supplies only its linked FIFO requests; no independent inventory exists. Hunger changes only after eating completes.

**Tech Stack:** Django, MySQL, Pydantic codex, SimPy 4.1.2, React, local Ollama System One (`d1:3b`) with hosted Jev as explicit fallback.

**Spec:** [Meal-service design](../../../docs/v2/meal-service-design.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md), [ADR-0022](../../../docs/decisions/0022-record-engine-owned-activity-outcomes.md), [ADR-0025](../../../docs/decisions/0025-recurring-staff-shift-schedules.md), [ADR-0029](../../../docs/decisions/0029-durable-demand-backed-meal-service.md).

**Execution Strategy:** `executing-plans` - order, batch, task, activity and UI projections share the same transaction/recovery semantics and need one continuous implementation context; per-task subagent handoffs would add reconstruction cost without making these dependent slices independently releasable. Use an independent Luna reviewer for exact-head review.

## Global Constraints

- The engine creates only choices grounded in hunger, an open typed meal window, role, schedule/break, knowledge, access, reachability and capacity. System One selects; it cannot invent or execute options.
- One selected choice creates at most one durable request. Saved answers, retries and restart cannot duplicate an order, production task or portion.
- Guest meals are in the restaurant during the three service windows. On-shift staff meals are in the staff room during the owner's break only. Do not route staff to the guest restaurant or interrupt work.
- The breakfast/lunch/dinner schedule has one canonical typed source shared with bootstrap, scenario coverage validation, option eligibility, run boundaries and labels. Bootstrap remains seeded, Jev-free and varied; no forced meals or handoff hunger target.
- Requests, batch membership, task ownership, events, activity time and state commit atomically. No database transaction spans a provider call.
- Keep meal waiting distinct from seat/resource waiting. Eating effects apply once, after service completes. Accepted requests survive window close.
- Cook tasks exist only to answer actual demand and are capped by on-shift worker capacity; orders and batches use stable FIFO sequences. Do not introduce arbitrary stock or generic inventory.
- SimPy objects are reconstructed. Persist semantic facts required to recover order, task, timing and resource chronology; never persist Python object state.
- Do not add queue observations, patience decisions, leave/return, room service, money, ingredients or spoilage in this slice.
- Update every plan checkbox only after its stated evidence exists. Keep the feature map, roadmap, ADR index and dashboard truthful.

## Review Focus

- At exact opening/closing times, guest options are generated only inside the half-open window; staff break eligibility is owner-specific and does not imply restaurant access.
- A cook completing a batch cannot create portions for unlinked/unrequested diners; one order cannot be served twice, and FIFO is preserved when orders arrive out of activity-creation order.
- A guest must not receive hunger relief while food is still being prepared, while waiting for a seat, or after interruption. Resuming/replaying completed eating must not apply the effect twice.
- Simultaneous meal choices, task creation, task completion and window close produce stable causal results regardless of provider response latency.
- Reconstructed boundary, process restart and recorded-choice replay preserve order lifecycle, batch claim, remaining duration, resource queue order and saved answers without provider re-calls.

## File Map

- `world/codex.py`, `world/scenario_contract.py`: canonical typed meal-window and production policy; no scattered clock strings. Bootstrap must not simulate past the 18:00 live handoff: breakfast/lunch can occur in its lead-up; dinner opens at live start and is handled by the live engine.
- `world/models.py`, next Django migration: durable meal requests and production batches with run ownership, stable sequence, explicit statuses, task/activity/decision/event links and database constraints/indexes justified by access paths.
- `world/rules.py`, `world/decision.py`: generate valid meal activity options and frozen packet semantics from pressure, window, location and staff break context.
- `world/scenario.py`, `world/bootstrap.py`, `world/services.py`, `world/engine.py`: meal location capacity/offerings, bootstrap alignment audit, order/task creation, FIFO batch assembly, production/eating time, queue reconstruction, atomic completion and wakeup reasons.
- `world/services.py` (current run/person serialization owner), `world/views.py`, `frontend/src/App.jsx`, `frontend/src/App.css`: scoped meal service and person/run inspection with order/batch/wait reasons and causal links.
- `world/test_rules.py`, `world/test_bootstrap.py`, `world/test_engine.py`, `world/test_services.py`, `world/test_api.py`: falsifiable policy, eligibility, time, recovery, privacy and UI-API coverage. Add focused modules only where current suite organization calls for it.
- `docs/decisions/0029-durable-demand-backed-meal-service.md`, `docs/decisions/README.md`, `docs/v2/meal-service-design.md`, `docs/v2/roadmap.md`, `docs/v2/feature-map.md`, and this plan: durable decision, behavior boundaries and measured evidence.

## Tasks

### Task 1: Close Stage 7a.2b and establish the baseline.

- [x] **1. Close Stage 7a.2b and establish the baseline.** PR #77 merged at `9412aef6dd5075e81349dbc310fb030e5b56a405` following fresh exact-head review. The existing plan's task 8 is checked here with its closeout evidence. Keep its local provider calls as routing evidence only; do not claim calibration.

### Task 2: Define and test the meal policy once.

- [x] **2. Define and test the meal policy once.** Extend the existing canonical breakfast/lunch definitions with dinner and typed service-window/activity metadata. Remove duplicated dinner coverage literals in `world/scenario.py`. Add exact-boundary tests for open/closed windows and role-specific restaurant/staff-room settings. Inspect bootstrap's existing `MEAL_WINDOWS` use; derive its window choices from the shared policy, but keep bootstrap strictly before 18:00. Dinner opens at the live cutover and must not leak bootstrap events across it. Prove same-seed replay and multiple-seed variation.

  Evidence: `python manage.py test world.test_bootstrap.HotelBootstrapKnowledgeTests world.test_rules.MealWindowEligibilityTests world.test_decision --noinput` passed 72 tests. A targeted bootstrap cutoff assertion failed when the bootstrap set included dinner, then passed after deriving pre-live windows.

### Task 3: Add durable order and production-batch state.

- [x] **3. Add durable order and production-batch state.** Add typed `MealRequest` and `MealBatch` models and migration. Requests have one owner, a service location/window, request sequence/time, status and decision/event/activity causes. Batches group a bounded FIFO order set, have their own lifecycle and link one-to-one to existing meal-preparation `StaffTask`. Validate all linked records belong to the same run; enforce unique batch/order assignment and invalid status/link combinations with database constraints where representable and service validation otherwise. Add only indexes needed for run/status/time and order-to-batch reads; verify MySQL migration SQL and query shape.

  Evidence: migration `0030_durable_meal_requests_and_batches` adds typed activity wait/window fields, request and batch state, uniqueness/status constraints and run/status/order indexes. `sqlmigrate` generated MySQL DDL; `makemigrations --check --dry-run` reported no changes. Three persistence tests cover one order per activity/run sequence, one batch per task, and rejected inconsistent status/timestamp/batch combinations.

### Task 4: Generate and apply service choices from state.

- [x] **4. Generate and apply service choices from state.** Extend activity eligibility so guests can select restaurant `eat` only in a meal window and staff can select staff-room `eat` only in their individual break while on shift. Typed options and frozen packets identify the service location and exact guest window or the employee's own catalogued break. Selection persists the selected window on the activity across travel. The request is created once the person reaches service, not when travel begins, so an interruption en route does not create an orphan order; only that service-entry demand wakes eligible cooks/supervisors. Invalid, stale, repeated or conflicting selections create no request. Cook task options expose bounded order/task facts, never diners' private needs.

  Ruling: request creation is tied to arrival at the service stage rather than choice application. This follows the meal design and prevents travel interrupted before arrival from becoming durable food demand.

  Evidence: the travelling-activity test failed when the frozen dinner choice lost its window, then passed after window persistence. Staff packet tests confirm System One receives that employee's schedule-derived break window. `MealWindowEligibilityTests` and the targeted service-choice test pass.

### Task 5: Fulfil requests through shared cook work and SimPy.

- [ ] **5. Fulfil requests through shared cook work and SimPy.** Create bounded FIFO batches only for unassigned orders, limiting open production work to available on-shift cook capacity. Use the shared StaffTask ownership/offer/release lifecycle. Add the typed preparation duration and portion cap to the codex. At production completion, atomically mark only linked orders ready and wake their eaters. Persist and reconstruct whether the activity awaits preparation or a seat. Prevent ready meals, task ownership and resource chronology from being duplicated or lost on interruptions/restarts. Continue already-accepted work after window close.

### Task 6: Verify eating effects, queues and transaction/replay boundaries.

- [ ] **6. Verify eating effects, queues and transaction/replay boundaries.** Tests must demonstrate that meal completion applies the hunger effect once; hunger does not fall during prep/seat wait, refusal/deferral, or interruption. Include later-created-but-earlier-arriving diners, simultaneous requests, FIFO batches, seat contention, accepted orders after close, no eligible cook, cook decline, stale choice and interrupted cook. Use an adversarial replay with recorded decisions and restart during preparation to prove exactly which path ran and that provider calls are not repeated. Audit same-time phase order and event/evidence causality.

### Task 7: Expose the actual service trace.

- [ ] **7. Expose the actual service trace.** Add API and React inspection for a person's request status/location/window, their activity wait reason and the causal decision; run detail shows batch/cook status, order count, seats and unresolved demand without leaking private owner-only state. Verify the 100-person floor plan still fits declared room capacities and that choosing a run/person displays valid empty and populated responses.

### Task 8: Run bounded multi-seed scripted service diagnostics.

- [ ] **8. Run bounded multi-seed scripted service diagnostics.** On fresh current-schema runs, test 100-person dinner, next-day breakfast and lunch over at least three seeds; let the scripted service reach each service endpoint, not an arbitrary short cap. Record chosen meal requests, eligible/served/unserved demand, batch count and duration, cook utilization, seat utilization, wait split by food/seat, backlog after close, hunger outcomes, boundary/provider counts, storage and representative traces. Do not add thresholds unsupported by the design; report stuck orders, pathological concentration or an unexplained bottleneck and resolve anything that prevents the stage exit.

### Task 9: Exercise real local System One.

- [ ] **9. Exercise real local System One.** Run a bounded, progressing local-provider scenario with at least one eligible guest choosing a meal and one cook deciding on preparation work. Confirm frozen packet contents, ordered provider/fallback identity, saved choices, activities and portion outcome in the UI/API. Provide enough wall time for the target, investigate stalls, preserve the run and report actual endpoint and limitations; do not turn this into a full-day/overnight acceptance claim.

### Task 10: Close and publish the slice.

- [ ] **10. Close and publish the slice.** Update this plan, ADR index, roadmap and feature map with exact merged commit, fresh exact-head review and run evidence. Apply the migration and current-schema runbook; clear incompatible disposable runs as needed and create fresh acceptance runs. Run backend suite, Django and migration drift checks, frontend lint/build and `git diff --check`; respect the repository pre-commit gate. Request fresh independent Luna review of the exact PR head, resolve findings, merge into `codex/version-2-simpy`, then fast-forward the destination checkout and confirm dashboard-derived plan status.


## Acceptance

The product demonstrates a complete owner-choice-to-cook-work-to-prepared-meal-to-eating path for guests and on-break staff, with deterministic timed mechanics and a visible causal record. Demand, preparation, seat use and hunger relief are separate facts. Scripted 100-person service across meal windows and multiple seeds proves the queue progresses and exposes its throughput; a real local-System-One run proves representative choices traverse the integrated provider path. Migration, boundary recovery, replay, API/UI inspection, and existing provider/privacy invariants pass. Evidence is bounded and does not claim calibrated capacities, overnight behavior or general inventory.
