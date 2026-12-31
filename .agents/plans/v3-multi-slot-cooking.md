# V3 Multi-slot Cooking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let one accepted, still-eligible cook commitment fill up to the Run's saved per-cook preparation capacity with independently timed seated meals, defaulting new V3 Runs to three slots per cook.

**Architecture:** SQL orders, committed work choice/commitment, and absolute deadlines remain authoritative. The restaurant domain fills free slots in stable FIFO order after the first explicit acceptance, new seating, and a committed preparation completion. A restaurant-owned projection rebuilds one SimPy `Resource` per cook and its in-use requests from SQL in the shared fenced Run environment.

**Tech Stack:** Django, MySQL, SimPy, Pydantic decision packets, local HTTP API, MCP, React/TypeScript.

**Execution Strategy:** `executing-plans` - the settings, order admission, shared runtime reconstruction and packet contracts are sequentially coupled; the session owner implements each task and a fresh reviewer checks the exact final diff.

**Spec:** `.agents/roadmaps/version-three/roadmap.md`, checkpoint 3 in `D:/survival-simulator-data/working/v3-sidechat-working-queue.md`, and accepted meal/work ADRs listed below.

## Global Constraints

- New first-hotel Runs save `meal_slot_capacity=3`; supported values remain `1, 2, 3, 4, 6`.
- The API owns defaults and authoritative validation. UI and MCP pass only caller-supplied overrides.
- Do not change the four-cook, two-per-shift rota or treat restaurant tables as cook slots.
- Keep explicit recipient acceptance for initial kitchen work and voluntary off-duty help; automatic FIFO slot fill is mechanics under that accepted commitment, not a new D1 choice.
- SQL is durable authority. SimPy resources, requests and timers are rebuilt projections in the existing Run-owned environment.
- A completion can use its just-settled accepted order as refill provenance only within the same atomic completion boundary. Do not revive a commitment after demand drains or another boundary ends the activity.
- Keep each order's deadline independent. A scheduled commitment may fill slots only while current V3 on-shift availability permits it; voluntary fill remains within the existing off-duty/break eligibility. Preserve route, activity, seating, shift and terminal-outcome rules without adding a new interruption or shift-extension policy.
- Do not add compatibility machinery solely to retain disposable Runs.
- Keep live System One observations separate from scripted mechanics evidence; do not force choices or claim population calibration from a finite observation.

## Review Focus

- A cook accepting one order must start no more than the saved capacity; race or retry cannot double-assign any order.
- Free slots must receive real eligible seated orders in stable FIFO order, including seating during an existing commitment and refill after a timer completes.
- A stale or declined offer, a diner who leaves, or a cook whose commitment is no longer eligible must not receive work implicitly.
- Every active order keeps its own due time through worker replacement, including simultaneous and staggered boundaries.
- Same-boundary completion must retain the accepted source long enough to refill even when every occupied slot completes together, then revalidate duty and presence.
- The setup, persisted configuration, API, MCP, UI, provider packet and active-preparation projection must agree on actual saved per-cook capacity and occupancy.
- Do not add or preserve older-definition behavior solely for disposable Runs. New current first-hotel Runs identify the saved capacity contract in definition 22/ruleset v20.

---

### Task 1: Add the saved V3 capacity contract

**Files:** `world/v3/hotel.py`, `world/v3/persistence.py`, `world/runs/setup/creation.py`, `world/mcp/server.py`, API/setup tests, frontend setup types/form/tests, scenario catalog/manifest and scenario tests.

**Interfaces:** `HotelSettings.meal_slot_capacity: int = 3`; the API setup payload declares default 3 and options `[1, 2, 3, 4, 6]`; `create_run` accepts an optional integer override and persists it in both `Run.meal_slot_capacity` and `v3_configuration.effective_settings`.

- [x] Add failure-first tests for the default, complete declared options, rejection outside the catalog, nondefault API/MCP override, persisted projection, and same-key retry after API defaults change.
- [x] Run the focused API tests before implementation and observe the expected failure for the missing default/version behavior.
- [x] Add typed API-owned setting validation and first-hotel definition 22/ruleset v20 for the current saved capacity contract.
- [x] Update the UI to render the declared slot options and submit a value only when it differs from the API default.
- [x] Run focused API, MCP, scenario, and frontend tests.

### Task 2: Persist accepted commitment and fill slots atomically

**Files:** `world/models.py`, a Django migration, `world/v3/restaurant.py`, `world/v3/choices.py`, `world/v3/work_dispatch.py`, `world/v3/persistence.py`, focused restaurant/work-offer tests.

**Interfaces:** Add nullable order fields for the cook's accepted work choice and `StaffWorkCommitmentName`. Add `fill_committed_cook_slots(run, at, *, cook_ids=None) -> list[int]`, owned by `world.v3.restaurant`; it locks the Run, chooses only still-eligible cooks with an active committed preparation, and atomically admits eligible seated orders in `(arrival_order, person.code, pk)` order until saved capacity is reached.

- [x] Add failure-first cases proving capacity 3 admits the accepted order and the next two FIFO orders, capacity 1 admits only the accepted order, and capacity 4 admits the accepted order plus three FIFO orders.
- [x] Prove an explicitly selected accepted order remains the initial accepted task, while later free slots receive the remaining eligible queue in FIFO order.
- [x] Prove seating during an active commitment and freed slots after staggered and same-time completions refill deterministically, without a new D1 choice per automatic assignment.
- [x] Prove a declined order and departed diner are skipped, a cook away from the kitchen starts no preparation before accepted return travel completes, and an order already filled under one commitment cannot be claimed by another cook.
- [x] Persist the initial accepted choice and commitment on the order. Copy that causal anchor to mechanics-filled orders and emit source-linked assignment/start events without fabricating per-order choices.
- [x] Reconcile offer/acceptance attempts against orders assigned through FIFO fill so stale acceptance fails closed and an order is never double-owned.
- [x] Run focused tests against unmodified behavior first, then implement atomic SQL admission/refill under the existing Run lock and update the failure-first tests.

### Task 3: Rebuild per-cook SimPy resources from SQL

**Files:** `world/v3/restaurant_runtime.py`, the narrow `world/v3/runtime.py` seam if required, runtime/persistence tests.

**Interfaces:** Restaurant runtime owns a `simpy.Resource(capacity=run.meal_slot_capacity)` for each cook and tracks resource requests by durable order ID. `sync_restaurant_timers(runtime, run)` reconciles both occupied requests from PREPARING SQL orders and independent deadlines from each order's `preparation_due_at`.

- [x] Add failure-first runtime tests for three occupied requests after restore, idempotent repeated synchronization, one released slot after SQL completion, replacement-worker reconstruction and independent staggered due times.
- [x] Prove an invalid SQL state over saved capacity fails reconstruction instead of silently queueing or losing a preparation.
- [x] Implement stable order-ordered reconstruction and post-commit reconciliation in the shared Run environment; no SimPy request may commit SQL or start work itself.
- [x] Verify warm-runtime synchronization and new runtimes from SQL preserve slot occupancy and due-order sets; exercise replacement-owner settlement of all recovered preparations exactly once.

### Task 4: Expose capacity and occupancy truthfully

**Files:** `world/v3/choices.py`, `world/v3/projections.py`, API schema/projection tests, MCP and frontend tests as needed.

**Interfaces:** Kitchen work packets report saved `concurrent_meal_capacity`, current `meals_in_preparation`, and `free_meal_slots`; active-preparation projection assigns current per-cook occupied slot numbers deterministically from SQL. Run details continue to expose the effective setting through the API/MCP.

- [x] Add failure-first assertions that provider input uses the Run's saved capacity and active count for default and nondefault settings, including multiple cooks, rather than a global one-slot constant.
- [x] Verify accept/decline context remains truthful for on-duty work and off-duty voluntary help and does not expose unrelated coworker state.
- [x] Verify API/MCP setup and Run projections expose three by default and an explicit override, with current active orders and distinct remaining deadlines; the UI renders slot assignments and each remaining timer.
- [x] Remove the V3 one-preparation hard-coded limit and single-slot presentation assumptions without changing restaurant seat semantics.

### Task 5: Validate mechanics, recovery, and current-roster scaling

**Files:** focused V3 tests, `.agents/research/` evidence summary if findings warrant it, the active plan, scenario/roster scale assessment.

- [x] Prove worker replacement during multiple preparations reconstructs owners, capacity claims and deadlines and settles each due order once.
- [x] Prove same-time preparation completions plus queued demand obey stable FIFO and atomic Run ownership; keep different cook deadlines independent.
- [x] Prove scheduled and voluntary commitment boundaries, remote return arrival revalidation, diner departure and existing interruption/attendance behavior remain within current contracts.
- [x] Keep scripted mechanics separate from live evidence: deterministic tests cover saved capacities 1, 3 and 4, multiple cooks, independent timers, FIFO refill, voluntary acceptance, stale/departed demand and replacement-worker settlement. Do not infer a larger scenario from these mechanics tests.
- [x] Run six bounded real-System-One observations at guest counts `1, 4, 12`, two fixed seeds each, from 18:00 through one full simulated day without forcing acceptance or imposing a provider-call cap. Record offers, responses and outcomes separately; export the bounded aggregate outside the disposable database. No side-chat review was available in the current session.
- [x] Make a finite recommendation for the four-cook rota and default three slots, with a concrete reassessment trigger; distinguish observed outcomes from idealized throughput.
- [x] Define and apply observation stop conditions for integrity/provider/dispatcher failures and non-progressing boundaries; reconcile ambiguous commands using the original idempotency key.

### Task 6: Promote the durable contract and close the slice

**Files:** new ADR-0097, `docs/decisions/README.md`, `.agents/roadmaps/version-three/roadmap.md`, this plan.

- [x] Record the V3 capacity/default, commitment/FIFO, durable SQL and SimPy reconstruction, API/MCP setting, current shift/interruption boundaries, and finite scaling recommendation in ADR-0097 amending ADR-0034, ADR-0058, ADR-0075, ADR-0076 and ADR-0095 as applicable.
- [x] Update the V3 roadmap with the actual implementation/evidence disposition and remaining future work. The v2 feature map disposition is unchanged.
- [x] Check off only implementation and validation items completed in this PR; leave hosted review/check/merge events to GitHub.
- [x] Run migration/check commands and the applicable focused local validations for this branch.

## Stop conditions

- Stop and ask only if source/accepted decisions expose a consequential unresolved choice about continued commitment, duty or interruption that cannot be preserved with the current contract.
- Stop mechanics work if SQL and warm/reconstructed resource projections diverge, any order is assigned twice or a slot begins without a valid accepted commitment.
- Stop live observation if state integrity or provider recovery is ambiguous; preserve and reconcile the original durable command rather than retrying with a new key.
- Do not run a population-scale or throughput claim beyond the supported first-hotel roster and guest-count configurations; report the missing scenario capability and recommendation from the highest actually tested range.
