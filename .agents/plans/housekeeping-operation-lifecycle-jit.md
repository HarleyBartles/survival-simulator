# Housekeeping Operation Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Reconcile and preserve the accepted housekeeping demand-to-completion lifecycle, distinguishing established demand, proven absence, and incomplete history for existing obligations and new work.

**Architecture:** Keep housekeeping demand and state transitions in `world.housekeeping`; keep one Run-owned transaction, fence, event accumulator, and runtime reconciliation in the existing coordinator. Domain operations read and write existing SQL task, Activity, visit, response, and event facts. No new attempt model, schema, API, event bus, or runtime owner is introduced.

**Tech Stack:** Django ORM, MySQL-backed Django tests, existing housekeeping and staff-work domain packages, fenced Run coordinator and retained SimPy runtime.

**Spec:** [ADR-0059](../../docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md), [simulation invariants](../../docs/v2/simulation-invariants.md), and [Stage 6 roadmap](../roadmaps/version-two/roadmap.md).

**Base:** Exact current `main@a33d90af59ad47d5aa9a4e0ec40058c746cefcca`.

## Current source and test disposition

- `world.housekeeping.demand.ensure_housekeeping_work` owns daily demand reconciliation and task creation. It delegates task closure to `rollover.close_housekeeping_task`; current `room_has_current_demand` collapses proven absence and incomplete history into `False`, so it cannot preserve an existing obligation without also risking new task creation.
- `world.housekeeping.rollover` carries the same running service task, owner, Activity identity and original `Activity.due_at` across repeated 06:00 cutoffs; it closes paused work at cutoff, suppresses duplicates after same-time completion, and reoffers supported physical locked-door failures only when `room_has_current_demand` returns true. The tri-state demand distinction is missing.
- `world.staff_work.task_choices.apply_staff_work_task_choice` writes RELEASED, clears the paused cleaning task owner, changes an unexpired task to AVAILABLE, and returns the next event sequence. `world.housekeeping.application.apply_housekeeping_boundary_choice` then closes that task whenever `room_has_current_demand` is false. This treats incomplete history as proof of no demand.
- A valid unresolved `StaffTask` is persisted evidence of an outstanding obligation when history is incomplete. At the 06:00 boundary, preserve its identity. For a paused task, retain its already-terminal `INTERRUPTED` Activity as unfinished history, set the same task AVAILABLE with no owner, advance only its expiry horizon, and invalidate pending offers/room-visit consent under their current contracts. A later acceptance creates a new Activity. Existing `staff_task_available` and `activity_interrupted` event vocabulary supports this without schema or enum changes. The carry-forward AVAILABLE event links to the latest persisted interruption for that task Activity, records `reason: unfinished_paused_attempt_carried_forward`, `task_id`, `activity_id`, and `outcome: unfinished_obligation_retained`; its actors are the current eligible availability audience, and the same task's `causal_event` points to the new AVAILABLE event. This is an availability/carry-forward record, not an abandonment or failure event.
- The current production path that persists `StaffTask.Status.PAUSED` is the room-visit deadline branch in `world/housekeeping/visits.py`; it also persists one `activity_interrupted` event for the linked Activity with a causal link to `room_visit_deadline_reached`. That establishes the carry-forward event's source parent. Do not infer any other paused-task source; if the exact source changes, refresh review.
- Existing package tests cover multi-day running continuity and SQL snapshot fields, exact 06:00 completion before demand generation, paused cutoff closure and rollback, positive demand-backed release, locked-door retry with and without demand, unsupported failure cause, replacement cancellation of a pending offer and visit, room consent/access, and reconstructed completion. Preserve these distinct cases.
- Add package-owned behavior coverage distinguishing unknown history for an existing obligation from unknown history for a new one. Existing tests prove complete-history absence closes work and current demand preserves/reissues it, but do not cover incomplete history for an existing task. Exercise the real paused-at-cutoff and release/failed-locked-door paths on existing valid tasks, plus an empty room without a task to prove unknown history still creates nothing.
- Session 1 owns the Run/coordinator and cross-boundary SQL/warm-rebuild proof in `world/test_services.py`. Do not edit that file, the coordinator, engine, or the shared SimPy capability plan.

## Accepted lifecycle and ownership

1. Model room-demand evidence as established, absent, or unknown. Established demand is current occupancy or a covered guest-use fact after the last successful clean. Absence requires an unoccupied room and complete history. An unoccupied room with incomplete coverage is unknown. Unknown never creates new work; an existing valid unresolved task proves its own outstanding obligation and can continue through its accepted lifecycle.
2. Accepted room visits preserve private per-occupant consent/refusal/silence, work-key purpose/knowledge, physical access, deadline, and cancellation behavior. A refusal or silence is not consent or proof of vacancy.
3. One demand-backed task is selected by ordinary D1 rules. Task acceptance remains voluntary/eligible and creates the normal full-duration cleaning Activity. A different worker never resumes the old worker's interrupted Activity.
4. Running service-stage cleaning survives every daily cutoff as the same task, owner, Activity and original `due_at`; only task `expires_at` advances. A same-time completion is persisted before demand reconciliation and suppresses duplicate generation.
5. A paused owner may resume before cutoff. If the task remains a valid unresolved obligation at 06:00 while history is unknown, preserve the same task AVAILABLE, clear owner, advance only its horizon and retain the already-INTERRUPTED Activity as non-resumable unfinished history. Expire pending offers, cancel pending room visits and ignore their responses under existing contracts; do not extend consent. For this paused-at-cutoff transition only, emit one existing `staff_task_available` event with reason `unfinished_paused_attempt_carried_forward`, task and Activity IDs, and `causal_event_sequence` linked to persisted pause/interruption history. This event conveys unfinished work and continuation of an obligation, not abandonment. Use existing eligible availability actors and set the task's `causal_event` to the new AVAILABLE event. An exact-time retry must first find that task/reason AVAILABLE event and avoid re-emitting it; this is idempotent from persisted task/event facts, not a new marker. When demand is established, retain daily replacement behavior; when absence is proven, close the task and preserve Activity history. Never revive completed, explicitly cancelled, invalid or validly superseded work.
6. Voluntary release preserves the interrupted Activity. If its horizon is open and demand is established or unknown, retain the same single AVAILABLE obligation for ordinary D1 acceptance; a later acceptance starts a new full-duration Activity. Unknown history cannot create another task. If absence is proven, close that obligation in the caller-owned transaction with the existing `housekeeping_clean_missed` event, reason `voluntary_release_no_demand`, actor `[releaser.code]`, and `causal_event_sequence` equal to RELEASED. Do not add failure-specific payload fields. The task becomes EXPIRED with no owner, its Activity remains INTERRUPTED, and no cleaning obligation stays live. The closure event uses the sequence immediately after RELEASED unless source shows an interposed event; advance the caller's next-event sequence for closure/cancellations without reuse or gaps.
7. Only the supported physical locked-door Activity failure can become available again. Preserve the FAILED Activity and actual actor/cause. Reoffer the same task when demand is established or unknown, provided its horizon remains open; ordinary D1 route, knowledge, access and schedule checks still apply. Unknown history preserves this existing task only. If absence is proven, close with the existing failure-linked missed event. Other failure causes do not retry.
8. Repeated processing is idempotent. At most one nonterminal cleaning obligation exists per room. SQL is authoritative; the single Run-owned SimPy projection is invalidated/rebuilt on uncertainty, not duplicated.

## Files and scope

- `world/housekeeping/application.py`: after RELEASED, distinguish unknown history from proven absence. Keep an open-horizon released obligation AVAILABLE under unknown history; retain the existing RELEASED-to-MISSED event contract only for proven absence.
- `world/housekeeping/rollover.py`: add a three-state demand query; keep the bool helper for new-task creation if useful. Reconcile failure and cutoff using explicit unknown/absent/established outcomes. For paused carry-forward, invalidate pending offers/visits, preserve INTERRUPTED Activity, clear owner and offer/review state, update the same task horizon/status/causal event, and use one allocated AVAILABLE event. Preserve existing failure-specific closure payload and callable event allocation.
- `world/housekeeping/demand.py`: prevent unknown history from creating a new task or closing a valid unresolved one; preserve same-time completion ordering and one-obligation identity. Keep running service progress and due time untouched.
- `world/housekeeping/tests/test_demand_lifecycle.py`: add package-owned real-path tests for incomplete-history existing task at cutoff, release and failure, unknown history without an existing task, consent invalidation, replay/idempotency, and new Activity after fresh acceptance. Retain complete-history absence, positive demand, rollback and exact-time cases. Do not edit `world/test_services.py`.
- `docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md`: make the demand gate and durable no-demand release event facts explicit while preserving the accepted policy.
- `docs/v2/simulation-invariants.md`: update invariant 18 only if the exact event/cause detail is needed to keep the canonical invariant aligned with ADR-0059.
- `.agents/roadmaps/version-two/feature-map.md`: distinguish unknown history from proven absence and record same-task paused carry-forward plus the existing-only rule for release/failure. Keep evidence/calibration and study execution claims unchanged.
- `.agents/plans/simpy-domain-operation-runtime-delivery-design.md` is owned by Session 1 for this wave. Do not edit it. The manager owns the shared parent source map and knot map.

## Execution sequence

### 1. Exact-plan review

- [ ] Refresh the plan's source and assignment references against exact main `a33d90af59ad47d5aa9a4e0ec40058c746cefcca` and include the accepted incomplete-history carry-forward semantics.
- [ ] Obtain a fresh read-only exact-plan review of this complete capability plan before rerunning the behavior test or editing production code.
- [ ] Resolve findings and repeat exact-plan review on the corrected plan.

### 2. Failure-first domain behavior

- [ ] Add failure-first package tests for unknown versus proven absence. Prove that unknown history does not create new work but preserves an existing valid unresolved task; complete-history absence still closes release/failure/cutoff work.
- [ ] Run the paused-at-06:00 case against unchanged production and require RED on same task identity/status/horizon/carry-event behavior, not fixture setup.
- [ ] Implement a source-derived three-state demand helper while retaining the existing boolean helper for callers that need a creation gate.
- [ ] At unknown-history paused cutoff, expire pending offers, cancel pending visits and ignore responses, preserve the already-INTERRUPTED Activity unchanged, clear owner/offer/review fields, set the same task AVAILABLE, advance its expiry horizon, and emit exactly one causal `staff_task_available` event with reason `unfinished_paused_attempt_carried_forward`, task/activity IDs and `outcome: unfinished_obligation_retained`. Link to the latest persisted Activity interruption, set task.causal_event to this AVAILABLE event, and use current eligible availability actors. Add no failure fields. Exact-cutoff replay finds the existing same-task/same-time/same-reason AVAILABLE event and emits no second event. Assert completed, cancelled, invalid and validly superseded tasks are not revived.
- [ ] Under unknown history, voluntary release stays on the existing RELEASED -> AVAILABLE path; proven absence retains the adjacent causal MISSED contract. Supported locked-door failure under unknown history returns that same task AVAILABLE linked to the actual failure; proven absence retains failure-linked closure.
- [ ] Verify a fresh acceptance creates a distinct full-duration Activity, with one obligation through cutoff/release/failure and no consent extension.
- [ ] Run focused new cases plus existing positive-release, failure, rollover, exact-time completion, rollback, consent expiry and room-visit reconstruction cases. Verify event adjacency, actor/cause, task/Activity states and at most one live obligation.
- [ ] Run the relevant full housekeeping package suite and Django/system/static gates for changed files. No live Run, provider/model call, or runtime resource is part of this work.

### 3. Durable contract and handoff

- [ ] Update ADR-0059 and its applicable invariant/feature-map wording only where needed to record the exact release/no-demand event and preserve all other accepted transitions.
- [ ] Review event sequencing with closures that also cancel a pending visit or open Activity; every emitted event receives one consecutive sequence and the returned accumulator is the next unused value.
- [ ] Obtain a fresh read-only exact-diff review after the final edits and address findings in this goal.
- [ ] Hand off the exact owner commit chain, current base/head, focused/full applicable results, failure-first mutation result, review, and helper cleanup. Session 1 owns the separate Run/coordinator and `world/test_services.py` proof.

## Stop conditions

- Stop if a source change would require new persisted schema, API shape, Run/coordinator ownership, engine ordering, or a new product rule not settled by ADR-0059 and the manager's exact release-closure contract.
- Stop if an event-sequence value cannot be advanced from the existing application result without a duplicate/skip or if a same-time event would have to be reordered. Report exact source/callback evidence to the manager.
- No live simulation Run, provider/model call, manager-owned plan/map edit, unrelated household/restaurant behavior, generic operation framework, or cleanup of another worktree/resource.
