# Housekeeping Operation Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Reconcile and preserve the accepted housekeeping demand-to-completion lifecycle, including demand-gated release, rollover, supported failure recovery, access/consent, and SQL-backed runtime reconstruction.

**Architecture:** Keep housekeeping demand and state transitions in `world.housekeeping`; keep one Run-owned transaction, fence, event accumulator, and runtime reconciliation in the existing coordinator. Domain operations read and write existing SQL task, Activity, visit, response, and event facts. No new attempt model, schema, API, event bus, or runtime owner is introduced.

**Tech Stack:** Django ORM, MySQL-backed Django tests, existing housekeeping and staff-work domain packages, fenced Run coordinator and retained SimPy runtime.

**Spec:** [ADR-0059](../../docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md), [simulation invariants](../../docs/v2/simulation-invariants.md), and [Stage 6 roadmap](../roadmaps/version-two/roadmap.md).

**Base:** Exact current `main@f58bb92b0788ce2ba758f41a6aa882f717880e26`.

## Current source and test disposition

- `world.housekeeping.demand.ensure_housekeeping_work` owns daily demand reconciliation and task creation. It delegates task closure to `rollover.close_housekeeping_task` and derives current room demand from occupancy plus complete guest-use history.
- `world.housekeeping.rollover` already carries the same running service task, owner, Activity identity and original `Activity.due_at` across repeated 06:00 cutoffs; closes paused work at cutoff; suppresses duplicates after same-time completion; and reoffers only supported physical locked-door failures with current demand. Unsupported failure causes remain claimed. Existing SQL facts are sufficient.
- `world.staff_work.task_choices.apply_staff_work_task_choice` writes RELEASED, clears the paused cleaning task owner, changes an unexpired task to AVAILABLE, and returns the next event sequence. `world.housekeeping.application.apply_housekeeping_boundary_choice` delegates this choice but does not recheck current room demand. Therefore a task can remain available after release without an occupant or covered guest use. This is the confirmed ADR-0059 gap.
- Existing package tests cover multi-day running continuity and SQL snapshot fields, exact 06:00 completion before demand generation, paused cutoff closure and rollback, positive demand-backed release, locked-door retry with and without demand, unsupported failure cause, replacement cancellation of a pending offer and visit, room consent/access, and reconstructed completion. Preserve these distinct cases.
- Add one package-owned real-path behavior test for a paused owner releasing after room demand has ended. It must reach RELEASED through `_apply_boundary`, then assert an immediately adjacent `housekeeping_clean_missed` event with reason `voluntary_release_no_demand`, causal sequence pointing to RELEASED, actor `[releaser.code]`, no failure-only payload, task EXPIRED with no owner, old Activity still INTERRUPTED, and no live cleaning obligation. The current uncommitted test is not valid RED evidence yet: its first baseline run stopped at fixture setup because the empty room was absent from the housekeeper's known locations. The fixture now supplies that knowledge; rerun it after this plan passes.
- Session 1 owns the Run/coordinator and cross-boundary SQL/warm-rebuild proof in `world/test_services.py`. Do not edit that file, the coordinator, engine, or the shared SimPy capability plan.

## Accepted lifecycle and ownership

1. Demand is current occupancy, or a guest-use history fact after the last successful clean when history coverage is complete. If an empty room's history is incomplete, fail closed and do not create/reoffer work.
2. Accepted room visits preserve private per-occupant consent/refusal/silence, work-key purpose/knowledge, physical access, deadline, and cancellation behavior. A refusal or silence is not consent or proof of vacancy.
3. One demand-backed task is selected by ordinary D1 rules. Task acceptance remains voluntary/eligible and creates the normal full-duration cleaning Activity. A different worker never resumes the old worker's interrupted Activity.
4. Running service-stage cleaning survives every daily cutoff as the same task, owner, Activity and original `due_at`; only task `expires_at` advances. A same-time completion is persisted before demand reconciliation and suppresses duplicate generation.
5. A paused owner may resume before cutoff. If still paused at cutoff, close the task, clear ownership and preserve its interrupted Activity. Generate replacement only when demand remains.
6. Voluntary release preserves the interrupted Activity. If the task horizon is open and current demand remains, retain one AVAILABLE obligation for ordinary D1 acceptance; a later acceptance starts a new full-duration Activity. If no demand remains, close that obligation in the same caller-owned transaction: write the existing `housekeeping_clean_missed` event with reason `voluntary_release_no_demand`, actor `[releaser.code]`, and `causal_event_sequence` equal to RELEASED. Do not add failure-specific payload fields. The task becomes EXPIRED with no owner, its prior Activity remains INTERRUPTED, and no cleaning obligation stays live. The closure event uses the event sequence immediately after RELEASED unless an existing operation must interpose another causal event; current source shows no such interposition. Advance the caller's next-event sequence for the closure and any subsequent cancellation events without reuse or gaps.
7. Only the supported physical locked-door Activity failure can become available again. Preserve the FAILED Activity and actual actor/cause. Reoffer at most one task only while current demand remains; ordinary D1 route, knowledge, access and schedule checks still apply. Without current demand or complete history, close with the existing failure-linked missed event. Other failure causes do not retry.
8. Repeated processing is idempotent. At most one nonterminal cleaning obligation exists per room. SQL is authoritative; the single Run-owned SimPy projection is invalidated/rebuilt on uncertainty, not duplicated.

## Files and scope

- `world/housekeeping/application.py`: after the existing shared choice helper writes RELEASED, re-read the task and apply the current-demand gate for guest-room cleaning only. Reuse housekeeping demand/closure policies. Seed a local event-sequence allocator from the helper's returned integer, pass the RELEASED event as a neutral causal parent, and return the allocator's next value after closure/cancellations.
- `world/housekeeping/rollover.py`: allow closure to use a general causal event and explicit closure actors without placing failure details in a non-failure event. Preserve the current failure-specific payload when `failure_event` is supplied. Keep callable sequence allocation used by daily demand/failure reconciliation compatible.
- `world/housekeeping/tests/test_demand_lifecycle.py`: retain current positive release and failure/cutoff/rollback cases; add the no-demand RELEASE-to-MISSED package test described above. Do not edit `world/test_services.py`.
- `docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md`: make the demand gate and durable no-demand release event facts explicit while preserving the accepted policy.
- `docs/v2/simulation-invariants.md`: update invariant 18 only if the exact event/cause detail is needed to keep the canonical invariant aligned with ADR-0059.
- `.agents/roadmaps/version-two/feature-map.md`: clarify that voluntary release remains available only when room demand exists; otherwise its single obligation closes with the causal release-linked missed event. Keep evidence/calibration and study execution claims unchanged.
- `.agents/plans/simpy-domain-operation-runtime-delivery-design.md` is owned by Session 1 for this wave. Do not edit it. The manager owns the shared parent source map and knot map.

## Execution sequence

### 1. Exact-plan review

- [ ] Refresh the plan's source and assignment references against exact main `f58bb92b0788ce2ba758f41a6aa882f717880e26`.
- [ ] Obtain a fresh read-only exact-plan review of this complete capability plan before rerunning the behavior test or editing production code.
- [ ] Resolve findings and repeat exact-plan review on the corrected plan.

### 2. Failure-first domain behavior

- [ ] Correct the existing test fixture so the paused owner knows the target room and can receive a RELEASE option while the room's current demand is absent.
- [ ] Run only the new package test against unchanged production. Confirm RED at the missing no-demand closure assertion, not during setup. If it fails earlier, repair the fixture and rerun before source changes.
- [ ] Add a regression mutation that bypasses the post-release demand gate and verify the behavior test fails for the missing closure. Restore source before continuing.
- [ ] Add neutral causal-parent and closure-actor inputs to `close_housekeeping_task`, preserving its existing failure-specific payload contract and its daily callable sequence behavior.
- [ ] Apply the post-RELEASE demand gate in `apply_housekeeping_boundary_choice` only for guest-room cleaning. Seed a local integer sequence allocator from `StaffWorkTaskChoiceResult.next_event_sequence` and pass a callable allocator to the closure helper. With the current paused-task shape, the retained Activity is INTERRUPTED and excluded from `OPEN_ACTIVITY_STATUSES`, so `MISSED` is immediately after RELEASED and consumes exactly one sequence. If existing related open Activity facts require cancellation, allocate each cancellation after MISSED and return the next unused sequence; never reuse a constant callback value.
- [ ] Run the new test and the existing positive-release, failure, rollover, exact-time completion, rollback and room-visit reconstruction cases. Verify event adjacency, task/Activity states, and one-live-obligation behavior.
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
