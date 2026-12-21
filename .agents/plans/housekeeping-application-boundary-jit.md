# Housekeeping application boundary JIT

**Status:** Active implementation plan

**Exact source base:** `ef0b7f586bb07ee549c91729c43a06e80a55e497`

**Scope:** one housekeeping application boundary across the current Run-owned decision path. This plan does not change housekeeping product behavior.

## Purpose and accepted contracts

Make housekeeping operation ownership explicit without moving the Run transaction, shared boundary sequence, or unrelated staff-work policy out of their current owners. The application boundary must compose demand-backed cleaning, room-visit access/consent, and direct cleaning-task choices while preserving their existing distinct rules.

Preserve [ADR-0059](../../docs/decisions/0059-housekeeping-active-cleaning-rollover-and-recovery.md): running service-stage cleaning retains its task, owner, Activity, and original `due_at` across repeated 06:00 cutoffs, irrespective of current demand; same-time completion is persisted before generation; paused work closes at cutoff with its interrupted Activity retained; voluntary release leaves one ordinary D1-reofferable obligation only while demand remains, and a later acceptance creates a full-duration Activity; a supported locked-door failure keeps its actual actor/cause and exposes at most one obligation only while demand remains; unsupported causes do not release work. All existing consent, access, privacy, knowledge, schedule and task eligibility rules remain in force.

Preserve [ADR-0058](../../docs/decisions/0058-domain-owned-operations-in-run-simpy-runtime.md): SQL is authoritative, one fenced Run transaction owns writes, event sequencing and command completion, and the Run-owned runtime remains the sole clock/phase coordinator. No new generic event bus, operation registry, runtime, persisted field, route, or API shape is in scope. Any existing conservative runtime invalidation and reconstruction remains intact.

## Current ownership map

- `world.housekeeping.demand` and `rollover` own 06:00 demand reconciliation, replacement, cutoff closure, and cause/demand policy.
- `world.housekeeping.visits` and `visit_choices` own visit arrival/expiry and private access/response resolution; `visit_projections` owns read projections.
- `world.housekeeping.task_choices` chooses an eligible cleaning task from a frozen category option without claiming it. Generic claim, resume, release, defer and task transition behavior remains in `world.staff_work.task_choices`.
- `world.staff_work.category_offer_choices` continues to own supervisor category offers, using the existing housekeeping selector as an injected dependency.
- `world.services._apply_boundary` owns the fenced transaction, selected-request validation, event/activity counters, decision status, general task dispatch, and delegation to `world.runtime.boundary_completion` for ordered touched-visit resolution. `advance_run`, `world.engine`, completion/runtime coordination and SQL reconstruction are outside this change.
- `world.housekeeping_demand` and `world.housekeeping_visits` remain compatibility facades. Existing public imports and patch targets remain valid.

## Intended application boundary

Add a typed `world.housekeeping.application` interface for the housekeeping choices currently split across the `_apply_boundary` dispatch branches. It accepts the already locked Run, person, frozen decision and selected typed option plus explicit current event/activity sequence, graph, and collaborators for existing route, selector, task-choice, visit-choice and evidence operations. It returns a typed result describing event/activity sequence changes, created activities, retry people, event/actor/payload updates, visit codes touched, and the one existing stale-category result that is recorded as `CLAIM_CONFLICT` and marked applied without immediate retry.

The boundary routes `RoomVisitAccessOption`, `RoomVisitResponseOption`, and direct `StaffWorkOption` for guest-room cleaning. It delegates visit rules to `visit_choices`, deterministic task selection to `task_choices`, and durable generic task actions to `world.staff_work.task_choices`; it does not duplicate those algorithms. A direct staff-work option for another template remains on the existing generic path. Supervisor category-offer dispatch remains owned by `world.staff_work.category_offer_choices`. `world.services` retains a compatibility façade and delegates this bounded dispatch; its transaction and `complete_applied_boundary` call stay in place. Do not move callbacks that encode existing patch lookup/ordering semantics without preserving their source and call timing.

## Behavior and test inventory

Retain the distinct demand lifecycle cases in `world/housekeeping/tests/test_demand_lifecycle.py`: shift/volunteer eligibility; overdue prioritization; daily target creation; stale history fail-closed behavior; daily idempotency/replacement; running continuity over repeated cutoff and no-demand cutoff; completion-before-generation at exactly 06:00; paused closure with Activity history; transactional rollback; supported failure with and without demand; failure at cutoff; unsupported failure cause; and replacement cancellation of pending offer/visit. Each protects an independent policy, failure or same-time ordering edge.

Retain the distinct room-visit cases in `world/housekeeping/tests/test_room_visit_lifecycle.py`: reconstructed expiration; private packet contents; actual arrivals and closing-time arrivals; late consent; empty-room and work-key access paths; no-answer key-or-leave choice; owner-only access knowledge; all-occupant consent through reconstructed completion; exact deadline rejection; atomic rollback and retry; interruption/frozen private choices; and housekeeper-only aggregate result. These assertions cover privacy, consent, access, timing, causal and recovery behavior rather than interchangeable outcomes.

Retain the relevant `world/test_services.py` application cases: knock/guest-experience ordering, manager category offers, `test_stale_direct_category_claim_applies_conflict_without_immediate_identical_refreeze`, `test_same_boundary_category_claim_revalidates_shared_frozen_candidates`, paused resume of the same Activity and remaining work, generated review/defer choice, and review-time gating before released-work reoffer. These prove stale-choice disposition, one-owner task choice and ordinary D1 recovery through persisted boundaries. Keep the `world/test_staff_offers.py` scheduled-housekeeping offer and recipient-choice journey on the existing generic staff-work path; `world/staff_work/test_schedule.py` remains its schedule-fit contract. Existing kitchen journeys and API suites remain outside the editing scope. The apparent FIFO/deterministic-generation concerns in meal tests are not housekeeping evidence and will not be changed here. Do not remove a test because it shares fixtures or vocabulary; change a test only for a demonstrated behavior gap, with a recorded reason and failure-first proof. Initial audit found no independently redundant housekeeping case.

## Acceptance

1. Existing behavior tests exercise real demand generation, access/consent, direct task selection and claim, same-time resolution, failure/recovery, rollback and SQL-reconstructed outcomes through their existing public service/advance path.
2. The application interface preserves all current persisted values, event kinds/payloads/order, privacy boundaries, retry behavior and task/Activity transitions. It performs no writes outside the caller transaction.
3. A stale frozen category selection with no eligible cleaning task retains its one `CLAIM_CONFLICT` event and applied-without-immediate-retry behavior. Ordinary non-housekeeping StaffWorkOptions and supervisor category offers retain their existing path.
4. Compatibility imports and monkeypatch lookup sites continue to work. `advance_run`, the engine, `boundary_completion`, runtime invalidation/rebuild, and API serializers are unchanged.
5. Existing focused demand, room-visit, staff-choice and relevant service tests pass. Any genuinely new or materially changed negative behavior assertion first fails under a targeted mutation, then passes after restoring production behavior. No assertion is added solely to prove a new function or import is called.
6. `git diff --check`, Django system checks and the affected test suites pass. Final source diff receives fresh read-only exact-head review before handoff.

## Implementation sequence and stop conditions

1. Preserve this exact-base map and obtain fresh independent plan review.
2. Implement the typed boundary in the housekeeping package, delegate only the mapped choice operations, and replace the three bounded housekeeping dispatch branches with one compatibility-preserving call. Keep transaction, option validation, event ownership, retry orchestration and post-choice visit resolution at current owners.
3. Run the mapped focused suites and inspect persistence/event outcomes; mutation-test only a behavior assertion if one is newly introduced or materially changed.
4. Obtain fresh exact-diff review, run changed-file static checks, verify resource cleanup, and hand off the exact commit/base and evidence for rolling integration.

Stop and report if actual callers require moving the Run transaction or shared same-time order, if a private-room response becomes visible to another owner, if compatibility lookup cannot be preserved, or if current persisted facts cannot express an accepted ADR-0059 transition. Do not resolve such a boundary by adding a generic framework or changing domain semantics.
