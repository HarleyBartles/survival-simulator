# Housekeeping Operation Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Reconcile and preserve the accepted housekeeping demand-to-completion lifecycle, distinguishing established demand, proven absence, and incomplete history for existing obligations and new work.

**Architecture:** Keep housekeeping demand and state transitions in `world.housekeeping`; keep one Run-owned transaction, fence, event accumulator, and runtime reconciliation in the existing coordinator. Domain operations read and write existing SQL task, Activity, visit, response, and event facts. No new attempt model, schema, API, event bus, or runtime owner is introduced.

**Tech Stack:** Django ORM, MySQL-backed Django tests, existing housekeeping and staff-work domain packages, fenced Run coordinator and retained SimPy runtime.

**Spec:** [ADR-0059](../../docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md), [simulation invariants](../../docs/v2/simulation-invariants.md), and [Stage 6 roadmap](../roadmaps/version-two/roadmap.md).

**Base:** Exact current `main@05cdbcfe1c49e9e7ff56806159dfb6ba23b95e8a` (merged PR #377).

## Current source and test disposition

- `world.housekeeping.demand.ensure_housekeeping_work` owns daily demand reconciliation and task creation. It uses tri-state room-demand evidence: established occupancy/covered use, proven absence, or incomplete-history unknown. Unknown history cannot create a task or prove an existing obligation resolved.
- `world.housekeeping.rollover` carries same-owner running cleaning, preserves valid paused and expired unresolved task identity at unknown-history cutoff, and distinguishes attempt cancellation from task-level MISSED or COMPLETED outcomes. The closed-horizon release and physical-door failure paths preserve the one existing obligation when demand is unknown.
- `world.housekeeping.application.apply_housekeeping_boundary_choice` applies the actual D1 release/accept decision and preserves the caller-owned Run event accumulator. Closed-horizon unknown-history release makes the same task AVAILABLE with a causal availability event; proven absence closes it through MISSED linked to RELEASED.
- A valid unresolved `StaffTask` remains durable obligation evidence when history is incomplete. A paused cutoff preserves the old terminal INTERRUPTED Activity and carries the same task as AVAILABLE, clears the owner, advances the task horizon only, invalidates pending offers and room-visit consent under existing contracts, and emits `staff_task_available` reason `unfinished_paused_attempt_carried_forward`, linked to the persisted Activity interruption. The already reviewed implementation and current tests prove this cutoff path, event, offer/consent invalidation and same-tick replay do not duplicate the task/event.
- `StaffTask.EXPIRED` alone is not a resolved outcome. At unknown-history cutoff, only a same-Run guest-room-cleaning task for the current guest room that expires exactly at cutoff and has no task-linked `housekeeping_clean_missed` or `staff_work_completed` is carried. Prior closure/completion prevents revival; an Activity cancellation alone remains attempt history.
- The current room-visit lifecycle package test `test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once` proves access/consent, a fresh cleaning start, runtime reconstruction and one completion, but starts from a separately constructed task. Session 1's `test_worker_cutoff_carries_incomplete_history_obligation_in_sql` proves the real worker cutoff, next D1 acceptance by a replacement housekeeper, a distinct full-duration Activity and SQL runtime rebuild to service start, but stops before that carried obligation completes. The missing package journey is to continue a cutoff-carried task through an actual post-rebuild D1 acceptance and one eventual completion, while preserving the old interrupted Activity and one task identity.
- Existing package tests already prove exact-time completion before 06:00 demand reconciliation, running cleaning across successive cutoffs, cutoff replay/no duplicate event or obligation, and pending offer/room-visit consent invalidation with ignored responses and unchanged consent deadline. Do not add duplicates for those behaviors.
- Session 1 owns the Run/coordinator and cross-boundary SQL/warm-rebuild proof in `world/test_services.py`. Do not edit that file, the coordinator, engine, or the shared SimPy capability plan. The package test complements the worker journey by proving housekeeping-owned transition through completion.

## Accepted lifecycle and ownership

1. Model room-demand evidence as established, absent, or unknown. Established demand is current occupancy or a covered guest-use fact after the last successful clean. Absence requires an unoccupied room and complete history. An unoccupied room with incomplete coverage is unknown. Unknown never creates new work; an existing valid unresolved task proves its own outstanding obligation and can continue through its accepted lifecycle.
2. Accepted room visits preserve private per-occupant consent/refusal/silence, work-key purpose/knowledge, physical access, deadline, and cancellation behavior. A refusal or silence is not consent or proof of vacancy.
3. One demand-backed task is selected by ordinary D1 rules. Task acceptance remains voluntary/eligible and creates the normal full-duration cleaning Activity. A different worker never resumes the old worker's interrupted Activity.
4. Running service-stage cleaning survives every daily cutoff as the same task, owner, Activity and original `due_at`; only task `expires_at` advances. A same-time completion is persisted before demand reconciliation and suppresses duplicate generation.
5. A paused owner may resume before cutoff. If the task remains a valid unresolved obligation at 06:00 while history is unknown, preserve the same task AVAILABLE, clear owner, advance only its horizon and retain the already-INTERRUPTED Activity as non-resumable unfinished history. Expire pending offers, cancel pending room visits and ignore their responses under existing contracts; do not extend consent. For this paused-at-cutoff transition only, emit one existing `staff_task_available` event with reason `unfinished_paused_attempt_carried_forward`, task and Activity IDs, and `causal_event_sequence` linked to persisted pause/interruption history. This event conveys unfinished work and continuation of an obligation, not abandonment. Use existing eligible availability actors and set the task's `causal_event` to the new AVAILABLE event. An exact-time retry must first find that task/reason AVAILABLE event and avoid re-emitting it; this is idempotent from persisted task/event facts, not a new marker. When demand is established, retain daily replacement behavior; when absence is proven, close the task and preserve Activity history. Never revive completed, explicitly cancelled, invalid or validly superseded work.
6. Voluntary release preserves the interrupted Activity. With an open horizon and established or unknown demand, retain the same single AVAILABLE obligation for ordinary D1 acceptance; a later acceptance starts a new full-duration Activity. Unknown history cannot create another task. The D1 packet still exposes RELEASE for an owner-paused task at a closed horizon; the staff-work transition then sets it EXPIRED. If history is unknown, return that same task to AVAILABLE, extend its horizon, and record `staff_task_available` with reason `released_obligation_carried_forward`, outcome `unfinished_obligation_retained`, and causal sequence to RELEASED. If absence is proven, immediately close the same task with the existing `housekeeping_clean_missed` event, reason `voluntary_release_no_demand`, actor `[releaser.code]`, and causal sequence equal to RELEASED. Do not add failure-specific payload fields. The closed task becomes EXPIRED with no owner, its Activity remains INTERRUPTED, and no cleaning obligation stays live. Allocate closure and cancellation events consecutively after RELEASED, returning the next unused sequence.
7. Only the supported physical locked-door Activity failure can become available again. Preserve the FAILED Activity and actual actor/cause. Reoffer the same task when demand is established or unknown, provided its horizon remains open; ordinary D1 route, knowledge, access and schedule checks still apply. Unknown history preserves this existing task only. If absence is proven, close with the existing failure-linked missed event. Other failure causes do not retry.
7a. At cutoff, `EXPIRED` status alone does not resolve a task. Carry forward only a current-Run guest-room-cleaning task targeting the current guest room, with expiry exactly at the cutoff and no linked `housekeeping_clean_missed` or `staff_work_completed` event. Any such closure/completion event prevents revival even if status is stale. An earlier Activity cancellation is attempt history, not task closure; the task still must satisfy the task-level predicate.
8. Repeated processing is idempotent. At most one nonterminal cleaning obligation exists per room. SQL is authoritative; the single Run-owned SimPy projection is invalidated/rebuilt on uncertainty, not duplicated.

## Files and scope

- `world/housekeeping/tests/test_demand_lifecycle.py`: extend the existing paused unknown-history carry/replay journey through a fresh actual D1 acceptance and the carried task's eventual completion after SQL runtime reconstruction. Assert one task identity, a distinct full-duration Activity, preservation of the old INTERRUPTED Activity, one completion event and no duplicate obligation. Do not duplicate the already covered cutoff offer/consent invalidation or replay assertions.
- `world/housekeeping/application.py`, `demand.py`, and `rollover.py`: audit the committed paths to keep the test aligned with the current source. Make a production change only if the new real-path test demonstrates a housekeeping-owned defect; preserve the coordinator boundary and all existing event facts.
- `docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md`, `docs/v2/simulation-invariants.md` invariant 18, and `.agents/roadmaps/version-two/feature-map.md`: verify that current accepted policy and implementation disposition remain aligned. Update canonical wording only if the audit finds a concrete mismatch; do not add test receipts or change study/calibration claims.
- `.agents/plans/simpy-domain-operation-runtime-delivery-design.md` and `world/test_services.py` are owned by Session 1 for this wave. Do not edit either file. The manager owns the shared parent source map and knot map.

## Execution sequence

### 1. Exact-plan review

- [ ] Refresh this existing capability plan against exact current main `05cdbcfe1c49e9e7ff56806159dfb6ba23b95e8a` and the merged #377 coverage. Retain the full accepted lifecycle contract; make the missing carried-task completion journey the only new behavior/test objective.
- [ ] Obtain fresh read-only exact-plan review before behavior or test edits. Resolve findings and repeat review on the corrected plan.

### 2. Complete the carried-obligation application journey

- [ ] Extend the existing package carry-forward journey without duplicating the already covered cutoff cancellation/replay cases: after cutoff carry, rebuild from committed SQL facts, freeze a natural D1 packet, and accept the same available task.
- [ ] Prove acceptance leaves the prior Activity terminal INTERRUPTED and creates a distinct new Activity with the full configured cleaning duration and correct due time.
- [ ] Rebuild the Run runtime from the accepted SQL state, advance to service completion, and prove one task identity reaches COMPLETE with exactly one activity-linked completion event and no duplicate room obligation.
- [ ] Prove the new/replacement assertion fails under a relevant mutation, restore the implementation, and rerun the focused package journey. If the test reveals a real housekeeping-owned source defect, repair only that package path under this plan; do not change Session 1's coordinator or `world/test_services.py`.
- [ ] Preserve the existing separate exact-time 06:00, repeated-cutoff, replay/idempotency, pending-offer expiry, consent cancellation/ignored-response, positive release/failure, proven-absence, rollback and reconstruction cases. Add no duplicate stale-offer or consent test unless the source audit identifies a contract not currently asserted.
- [ ] Run focused affected package tests, full `world.housekeeping.tests`, applicable static/system checks, and exact-diff review. No live Run/provider/model call or runtime resource is part of this work.

### 3. Contract and handoff

- [ ] Confirm ADR-0059, invariant 18 and the housekeeping feature-map disposition still match the merged behavior; update canonical text only if source/test evidence exposes a real mismatch. Do not change study/calibration claims.
- [ ] Keep event sequencing, transaction/fence ownership and runtime invalidation/rebuild with Session 1's coordinator; do not edit the shared SimPy plan, manager-owned map or `world/test_services.py`.
- [ ] Hand off exact owner commit(s), base/head, focused/package results, mutation restoration, exact-diff review and helper cleanup to the manager. Session 1 owns the separate SQL/worker boundary test.

## Stop conditions

- Stop if a source change would require new persisted schema, API shape, Run/coordinator ownership, engine ordering, or a new product rule not settled by ADR-0059 and the manager's exact release-closure contract.
- Stop if an event-sequence value cannot be advanced from the existing application result without a duplicate/skip or if a same-time event would have to be reordered. Report exact source/callback evidence to the manager.
- No live simulation Run, provider/model call, manager-owned plan/map edit, unrelated household/restaurant behavior, generic operation framework, or cleanup of another worktree/resource.
