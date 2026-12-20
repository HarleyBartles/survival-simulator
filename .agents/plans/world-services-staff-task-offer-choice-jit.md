# Staff task offer choice operation JIT

Status: refreshed for exact shared integration base `ec4d7e1eeeaf1035f41102be000ae586bee99cc6` on 2026-12-20. Since `421ead8b3b1881f75495ef906b4c3c044c85c468`, shared commits extracted advance-event materialization and Run-list projections, and refreshed the Run-lifecycle and decomposition plans. The source changes are confined to `world/runtime/advance_events.py`, `world/api/projections/runs.py`, and their `world.services`/`world.views` call sites; neither selected task-offer branch nor focused test modules changed. The broad Session 2 hotel-operations goal remains active. This is one behavior-preserving extraction from the Run-bound `_apply_boundary` coordinator. No product behavior, API, schema, migration, provider, or RunRuntime change is in scope.

## Selected operation

Move the persisted direct task offer, acceptance, and decline handler for `StaffTaskOfferOption` with a non-null `task_id` from `world.services._apply_boundary` into `world.staff_work_offer_choices`. At this base it is the branch beginning at `world/services.py:4102` and ending immediately before the `RoomVisitAccessOption` branch at line 4410.

This is a cohesive cross-domain staff-work operation: it validates a frozen choice against locked current task/person/request state, then records a direct supervisor offer, the recipient's acceptance or decline, or a conflict. It spans kitchen, housekeeping, and reception task templates. Keep it outside a service-specific package and keep shared vocabulary/schedule policy in `world.staff_work`.

Do not move or alter:

- the earlier `StaffTaskOfferOption` branch for category offers whose `task_id` is `None` (around line 2980);
- the separate `StaffWorkOption` claim, resume, release, and defer handler (around line 4580);
- `_apply_boundary`, the Run/Boundary lock and revision checks, transaction, generic decision application, boundary history, queue/task refresh, or retry-owner decision freezing;
- `advance_run`, RunRuntime, APIs, models, schemas, or accepted staff-work semantics.

## Source, ownership, and compatibility map

At exact base `ec4d7e1eeeaf1035f41102be000ae586bee99cc6`, `_apply_boundary` owns one atomic Run operation and invokes this branch after selecting a saved answer from the frozen `DecisionPacket`. The branch locks the selected `StaffTask` and relevant recipient/request rows inside that transaction. It currently updates coordinator-owned locals consumed after the branch: `next_event_sequence`, `next_activity_sequence`, `created`, `retry_person_codes`, `event_kind`, `event_actors`, and `option_payload`. Preserve this handoff explicitly with a small typed result; the operation must not mutate hidden coordinator locals or open a nested transaction.

The new module must not import `world.services`. Several branch helpers are currently service globals and are intentionally shared with category-offer, ordinary-claim, snapshot, or availability paths. Keep their call-time lookup and inject them from the existing service caller through a small operation-specific collaborator record: `_validate_staff_task_scope`, `_staff_task_service_seconds`, `_staff_task_shift_conflict`, `_route_arrives_before_deadline`, `_frozen_offer_commitment`, `_rostered_for_meal_task`, `_reception_request_has_open_slot`, `_record_staff_task_offer_conflict`, `_eligible_staff_codes`, `_interrupt_sleep_for_direct_offer`, `route_between`, `staff_duty_context`, `STAFF_WORK_DEFINITIONS`, and `OPEN_ACTIVITY_STATUSES`. This preserves current monkeypatch behavior and avoids moving shared helpers or creating dependency cycles. Import ORM models and typed option/event enums from their owning modules. Repository test/source search found the direct-offer wake helper as an exercised `world.services` patch point; its existing rollback injection must continue to work.

Return a typed effect result rather than mutating coordinator locals. It carries the updated event/activity sequence, created-activity count, retry-person additions, event kind/actors, and updated option payload. The coordinator applies these effects at the existing branch position and then runs its unchanged generic decision/event/history logic. Keep the operation-specific collaborator record and effect result limited to this handler; do not introduce a generic dispatch framework.

The handler's direct effects are:

- `OFFER`: validate direct-report and eligible-job relations; offerer duty; available, unowned, unexpired task; reception queue slot/deadline when applicable; route, known location, access, schedule fit and offer expiry. A successful offer sets OFFERED fields without claiming the task, emits `OFFER_CREATED`, invokes the existing direct-offer wake operation, and queues the recipient for a fresh choice. An invalid offer records the current typed conflict and retry behavior.
- `ACCEPT`: revalidate the frozen offer, current recipient ownership/activity, task reachability/access, reception deadline, frozen versus current duty/volunteer commitment (including the accepted meal-window roster rule), and pending meal demand. Success claims the task, starts the current activity at the current route/stage and duration, and emits `OFFER_ACCEPTED` causally linked to the offer. Conflicts retain current conflict event, payload, and retry semantics; an exhausted meal task retains its current expiry behavior.
- `DECLINE`: only a currently pending, unexpired offer reaches the decline path. It clears the offer fields, returns the still-unexpired task to AVAILABLE, emits `OFFER_DECLINED`, applies the existing bounded response cooldown to both participants, recomputes eligible workers, and emits/retries reopened availability exactly as today. A stale or expired offer follows the existing `OFFER_NOT_PENDING` conflict path without decline, cooldown, or reopen effects; do not widen decline eligibility.

All event sequence numbers, event kinds/actors, causal event and decision references, payload contents, task fields, activity sequencing, conflict handling, and retry ordering are compatibility requirements. Keep `_apply_boundary` and existing `world.services` imports/patch points intact.

`world/test_staff_offers.py::StaffTaskOfferPacketTests` exercises direct offer creation, acceptance, volunteer commitment, decline/cooldown, stale and conflicting choices, same-boundary task contention, and supervisor validation through the persisted boundary path. `world/test_services.py::DirectSupervisorSleepOfferWakeTests` verifies successful wake and that wake/task writes roll back together. In particular, the rollback test patches `world.services._interrupt_sleep_for_direct_offer`; pass this existing call-time collaborator into the new operation so that the established patch still intercepts the write. Keep the tests in their current modules; do not add import-placement or source-shape tests.

## Implementation and review sequence

1. Before source edits, obtain fresh independent exact-plan review of this JIT plus the refreshed parent workstream map. Fix all findings and repeat review against the exact revised candidate.
2. Add `world.staff_work_offer_choices` with no dependency on `world.services`. Keep direct ORM writes under the existing caller transaction. Pass call-time service collaborators in the operation-specific record listed above to preserve established dynamic patch behavior, especially `_interrupt_sleep_for_direct_offer` and shared task-validation/conflict helpers.
3. Have the operation return the coordinator effects listed above. Apply those effects at the existing branch location and leave generic `_apply_boundary` event/status/revision/history work in place.
4. Preserve the existing behavior tests. Run `world.test_staff_offers` and `world.test_services.DirectSupervisorSleepOfferWakeTests`, then applicable Django checks, migration drift check, and `git diff --check`. There is no behavior assertion addition in this structural slice; if an uncovered behavior gap is discovered, add only a real caller-path assertion and prove it fails under a relevant mutation before restoring the implementation.
5. Obtain a fresh read-only review of the exact source diff and fix/re-review findings. Deliver the plan and implementation commits, exact base/head, focused results, review result, and cleanup status to the manager for sequential cherry-pick onto `codex/repo-decomposition-integration`. Do not edit the shared branch or create a PR to main.

Acceptance requires unchanged persisted-boundary behavior for OFFER, ACCEPT, DECLINE and conflict paths; existing compatibility imports and the service-level wake patch must still work; event and activity ordering, Run lock/transaction/revision/fencing, retry behavior, and downstream decision freezing remain caller-owned; the new module has no `world.services` dependency; focused existing behavior tests and fresh exact-plan/source reviews pass.

## Completed artifact custody

The active parent [hotel-operations workstream JIT](hotel-operations-service-domains-workstream-jit.md) remains live because it includes kitchen, restaurant, housekeeping, reception, and shared staff-work decomposition. The broader [restaurant sequence](domain-architecture-restaurant-sequence.md) also retains future and mixed operation scopes. Preserve both; this child plan does not complete or replace either artifact.
