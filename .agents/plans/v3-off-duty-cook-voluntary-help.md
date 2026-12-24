# V3 Off-Duty Cook Voluntary Help Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a physically present off-duty cook voluntarily accept real seated meal demand in new v3 Runs while preserving personal choice, demand ownership, and historical ruleset behavior.

**Architecture:** Reuse the typed kitchen work option and existing D1, Run-lock, event, order, SimPy, and fenced recovery paths. Persist per-cook, per-order declines so a person is not repeatedly prompted and another eligible cook can be considered. New Runs pin a v2 declared-hotel ruleset; Runs pinned to v1 keep their prior eligibility.

**Tech Stack:** Django, MySQL, Pydantic decision packets, existing v3 restaurant and Run worker, SimPy timers, typed staff work contracts, and scenario ruleset identity.

**Execution Strategy:** `executing-plans` - eligibility, choice, and durable order ownership share the existing Run-first transaction and worker boundary, so one owner should implement and verify the integrated path before whole-change review.

**Spec:** [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), amended by [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md)

## Global Constraints

- On-shift due work remains scheduled duty; off-duty work is voluntary and does not count as scheduled coverage.
- Work is offered only for a real seated order to a qualified cook physically present in the kitchen.
- A cook remains free to choose existing pressure-backed personal actions; employment alone never forces work.
- A decline is durable for that cook and that order, and does not suppress another cook or that cook's later scheduled-duty eligibility.
- Runs pinned to the prior `v3.declared_hotel.v1` ruleset retain prior behavior; new v3 Runs use `v3.declared_hotel.v2`.
- The engine owns eligibility, task identity, shift classification, order status, and preparation mechanics. D1 chooses only among frozen eligible actions.
- Accepted preparation continues through existing absolute deadlines, SQL state, Run locking, and replacement-worker recovery.

## Review Focus

- Historical v3 Runs with the v1 ruleset must not gain off-duty volunteer choices after code deployment.
- Off-duty choices must distinguish `VOLUNTARY` from `SHIFT_DUTY`, include a decline path, and preserve currently eligible pressure-backed personal actions.
- A decline must not re-prompt the same cook for the same order at the same simulated time, but must leave the order available to another eligible cook.
- A stale or raced acceptance/decline must not claim or suppress work after the order, Run, cook, or duty classification changes.
- Worker replacement after an off-duty cook accepts must retain one choice-linked preparation and its original due time without duplicate outcomes.

---

### Task 1: Pin new Run ruleset and persist volunteer declines

**Files:**
- Modify: `world/v3/persistence.py`
- Modify: `world/scenarios/manifest.py`
- Modify: `world/models.py`
- Create: `world/migrations/0109_v3cookworkdeferral.py`
- Test: `world/v3/tests.py`
- Test: `world/scenarios/tests/test_scenario_manifest.py`

**Interfaces:** Add `run_supports_off_duty_cook_volunteer(run) -> bool`, true only for a v3 first-hotel Run pinned to `v3.declared_hotel.v2`. Add `V3CookWorkDeferral` with `order`, `cook`, one-to-one `choice`, and `deferred_at`; enforce one decline per `(order, cook)` in SQL. New `create_run` results pin the v2 ruleset. Do not reinterpret existing v1 Runs or change their manifest, meal windows, or projections.

- [ ] **Step 1: Write failing ruleset and storage tests.** Assert a newly created v3 Run pins v2, a v1 first-hotel Run does not support voluntary cook work, and v2 does. Assert SQL rejects duplicate `(order, cook)` declines and that a decline retains its originating choice.
- [ ] **Step 2: Run focused tests and verify they fail** because the helper/model/ruleset are absent.
- [ ] **Step 3: Implement the ruleset gate, Run creation identity, and durable decline model/migration.** Keep scenario definition versions and historical rows unchanged.
- [ ] **Step 4: Run focused tests and verify they pass.**

### Task 2: Freeze voluntary choices with personal alternatives

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/worker.py`
- Modify: `world/codex.py` to validate the voluntary kitchen deferral contract
- Test: `world/v3/tests.py`
- Test: `world/v3/test_staff_meals.py`

**Interfaces:** Add a cook commitment resolver that returns `SHIFT_DUTY`, `VOLUNTARY`, or no eligibility from the current Run ruleset, canonical schedule, location, active journeys, and live demand. On-shift cooks retain existing demand-backed choices. For off-duty cooks, freeze `StaffWorkOption` accept and per-order defer options with `commitment=VOLUNTARY`, `remaining_shift_seconds=None`, and only seated orders that cook has not declined. When an off-duty cook already has eligible personal pressure choices, include the volunteer options in that same frozen person packet and route the selected typed option to its existing personal or cooking apply path. When there is no eligible personal pressure action, a volunteer packet may contain only the real work and explicit decline alternatives.

- [ ] **Step 1: Write failing eligibility and packet tests.** Cover no demand, non-kitchen location, incompatible active journey, prior per-order decline, on-duty duty classification, off-duty voluntary classification, and an off-duty cook's due personal action coexisting in the same frozen packet. Pair a v2 positive worker case with a v1-pinned negative case using the same seated demand and off-duty cook; prove the v1 worker path cannot expose or freeze volunteer work while v2 can.
- [ ] **Step 2: Run the focused tests and verify they fail** on current on-shift-only eligibility, task-only packet construction, and missing decline options.
- [ ] **Step 3: Implement the engine-owned eligibility and packet composition.** Preserve stable cook/order ordering and all existing D1 candidate identity rules.
- [ ] **Step 4: Run the focused tests and verify they pass.**

### Task 3: Apply acceptance and decline atomically

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/restaurant.py`
- Modify: `world/codex.py` only if an existing `StaffWorkOption` validator rejects the valid typed kitchen decline
- Test: `world/v3/tests.py`

**Interfaces:** `apply_cook_choice` revalidates source revision, ruleset, current duty commitment, physical kitchen presence, selected order status, and that the order is not already deferred by this cook. Accept starts preparation through the existing order path and persists the frozen `choice.commitment`. Defer creates the unique `V3CookWorkDeferral` and a person-scoped causal decline event in the same Run-locked transaction. A decline does not change order status or ownership. Existing callers of `start_preparation` retain scheduled-duty semantics unless they supply and pass revalidated `VOLUNTARY` eligibility.

- [ ] **Step 1: Write failing accept/decline tests.** Prove the accepted option is voluntary, starts exactly one preparation linked to the choice, and records the commitment; prove decline creates one durable row/event and leaves the order available to the next cook.
- [ ] **Step 2: Run the focused tests and verify they fail** for off-duty acceptance, typed decline, and choice-linked durable deferral.
- [ ] **Step 3: Implement atomic revalidation and application** under the existing Run lock, preserving stale-choice behavior and event order.
- [ ] **Step 4: Run the focused tests and verify they pass.**

### Task 4: Reconsider work without loops and recover accepted preparation

**Files:**
- Modify: `world/v3/choices.py`
- Modify: `world/v3/worker.py`
- Modify: `world/v3/persistence.py` only if runtime reconstruction needs an order timer adjustment
- Test: `world/v3/tests.py`

**Interfaces:** `next_choice_available` and `resolve_cook_one` consider on-shift cooks first, then eligible off-duty volunteers with at least one undeferred seated order. After a decline, the next eligible cook can be considered at the same simulated time; the declining cook is excluded for that order. A new seated order can offer that cook a new voluntary choice. If no cook is currently eligible, include the next relevant cook shift start as a durable worker boundary so scheduled duty can resume consideration. Accepted work keeps the existing persisted preparation deadline across worker replacement.

- [ ] **Step 1: Write failing worker tests.** Cover same-time handoff after one volunteer declines, no repeat prompt for the same cook/order, a new order restoring that cook's eligibility, scheduled duty reappearing after a shift boundary, and replacement-worker completion of one accepted preparation.
- [ ] **Step 2: Run the focused tests and verify they fail** on current `next_choice_available` and worker wake behavior.
- [ ] **Step 3: Implement worker selection and shift-boundary reconsideration** without adding a second scheduler or mutating orders on decline.
- [ ] **Step 4: Run focused worker/runtime tests and verify they pass.**

### Task 5: Promote the contract and verify the capability

**Files:**
- Modify: `docs/v3/first-hotel-invariants.md`
- Modify: `.agents/roadmaps/version-three/roadmap.md`
- Modify: `.agents/roadmaps/version-two/feature-map.md` only if its v3 disposition needs reconciliation
- Test: `world/v3/tests.py`, `world/v3/test_staff_meals.py`, and relevant migration checks

- [ ] **Step 1: Add an invariant for voluntary off-duty cook work**, demand, person agency, ruleset pinning, per-order declines, and durable accepted work.
- [ ] **Step 2: Update the roadmap** with stage 4 complete and this bounded stage-6 slice in progress; preserve the distinction between scripted mechanics evidence and provider-quality evidence.
- [ ] **Step 3: Prove meaningful failures.** Temporarily mutate the ruleset guard, volunteer eligibility, decline exclusion, and worker deadline recovery in turn; confirm the corresponding behavior test fails for its intended reason, restore each mutation, and rerun the focused suite.
- [ ] **Step 4: Run focused tests, migration checks, and the complete Django suite with four workers** using the worktree runner. Do not run the frontend suite unless the diff adds frontend changes.
- [ ] **Step 5: Create a bounded scripted v3 Run** that reaches real seated meal demand while a qualified cook is off duty at the kitchen, observes a volunteer choice, and replaces the worker after acceptance. Inspect Run ruleset, person packet, commitment, decline/accept events, order ownership, deadline, and recovery; preserve the Run and report the provider destination and fallback accurately.
- [ ] **Step 6: Obtain a fresh independent whole-change review of the exact final diff**, resolve findings, then publish a draft PR and require all four hosted checks green on the exact head before the ready transition.

**Stop conditions:** Stop if voluntary choice cannot be represented by the existing typed staff-work contract without changing historical v1 Run behavior; if a cook's personal-pressure alternatives cannot remain eligible in the same frozen packet; if decline cannot be scoped durably to the actual order and person; or if worker ownership/recovery would require an unfenced simulation path.
