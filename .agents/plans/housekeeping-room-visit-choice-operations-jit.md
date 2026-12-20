# Housekeeping room-visit choice operations JIT

Status: the initial exact-plan review PASS at base `4b8a78f4e632c24d98079b0bc12aeb7de7b054dd` authorized the implementation. Source implementation and validation passed: room-visit lifecycle suite 14/14, Django check, migration drift, Ruff, compileall and diff-check. Exact-diff review PASS at `2519f6ad`. Current PR-target source map refreshed to `9c8e4e329094f162f78a6ab02f74f463f62310f9`; fresh exact-plan review PASS on this refreshed map. The refreshed full owner diff is pending final exact-diff review.
Exact integration base: `9c8e4e329094f162f78a6ab02f74f463f62310f9` (manager-owned PR #363 candidate).
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).

## Objective and boundary

Move the room-visit choice application and touched-visit resolution responsibility from `world.housekeeping.visits` into a new `world.housekeeping.visit_choices` module. The cohesive operation group is:

- `apply_room_visit_access_choice`
- `apply_room_visit_response_choice`
- `resolve_touched_room_visits`
- `RoomVisitAccessChoiceResult`, `RoomVisitResponseChoiceResult`, and `RoomVisitResolutionResult`

Keep `world.housekeeping.visits` as the package compatibility surface for these names. Keep `world.housekeeping_visits` as the existing flat compatibility facade. Do not change `world.services` choice imports, callsites, test patch targets, or the Run/Boundary coordinator. `world.housekeeping.visits` continues to own room-arrival/deadline event application, request creation, experience persistence and cleaning-task release helpers. Do not change behavior, API/schema, event or Evidence payloads, timing, task/activity state, or transaction scope.

This is a domain-internal operation split: room-visit owner choices and their touched-request resolution have a distinct decision/application responsibility from boundary event processing and request/task persistence. It follows the existing `world.housekeeping.task_choices` and `world.reception.*_choices` package pattern. Keep callback dependencies explicit; `visit_choices` must not import `world.services` or `world.housekeeping.visits`.

## Exact current source map

The initial source map at `4b8a78f4` established:

- `world.housekeeping.visits` is a 598-line module with four result dataclasses and separate functions for engine boundary events, owner access choice, private guest response choice, touched-visit resolution, request/experience persistence, and cleaning-task release. Its choice functions have no direct call from tests; `world.services` imports their names through the flat `world.housekeeping_visits` compatibility facade. The service globals and `_apply_boundary` branches are the production call/patch surface.
- `apply_room_visit_access_choice` owns the selected housekeeper `USE_KEY`/`LEAVE` transition. It locks and validates the expired request/task/activity, calls the passed task-release callback, records the event and optional occupancy observation, and returns event/payload/retry/history-cause data.
- `apply_room_visit_response_choice` persists one occupant's private response with the selected decision and causal event, calls the passed experience recorder, and returns its touched request code.
- `resolve_touched_room_visits` locks requests/responses in stable order and applies the aggregate refusal or all-occupants-allowed outcome, using explicit cleaning-window, skip-recording, experience and task-release callbacks. Its result supplies the coordinator's next event sequence, retry owners and activity-history causes.
- The three result types and the functions above are independent of module globals in `visits.py`; their operation dependencies can remain arguments. They can move together without importing or calling a sibling module.
- `apply_room_visit_boundary_events`, `_record_room_visit_experience`, `_create_room_visit_request`, `_release_room_visit_task`, `_cleaning_window_open`, `_release_cleaning_task`, and `_record_cleaning_window_skip` remain in `world.housekeeping.visits`. The event loop in `world.services.advance_run` is separate from choice application and remains unchanged by this slice.
- `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests` contains 14 real coordinator cases for private consent, expired/no-answer access, occupancy evidence, exact deadline handling, cleaning start/skip, reconstruction and rollback. Current tests call through existing service entry points. No test imports or monkeypatches the proposed new module path.

## Refresh against PR #363 head `9c8e4e32`

The intervening PR #363 delta extracts the contiguous post-choice completion tail from `world.services._apply_boundary` to `world.runtime.boundary_completion.complete_applied_boundary`. The service wrapper still resolves and passes `resolve_touched_room_visits` as an explicit callback. The extraction does not alter the room-visit choice implementation or its behavior tests. This JIT's destination module remains compatible: `world.housekeeping.visits` re-exports the moved resolver, the existing service import binding remains valid, and `boundary_completion` invokes the callback supplied by the service. No test patch target changes are needed. The current target adds no import cycle or ownership conflict for `world.housekeeping.visit_choices`.

The implementation began under the prior exact-plan PASS on `4b8a78f4`. This source-map refresh records the chronology accurately; its review gates final handoff and does not retroactively gate already authorized edits.

Before editing, recheck current callsites/imports and test patch targets. If a caller depends on a module-global lookup from inside a moved function, keep that lookup at its existing service/package wrapper or pass the current callback explicitly; do not move or rename the `world.services` symbols.

## Behavior and ownership contracts

Preserve the current choices and causal path exactly:

- Keep one independent, private response per physically present occupant; do not expose another resident's identity or answer.
- Preserve stale-request checks, deadlines, response statuses, room occupancy observation, task/activity transitions, and the explicit choice needed before entry or departure.
- Preserve event sequence and causal links, owner-scoped Evidence, retry-person sets, activity-history causes, and the coordinator's application order.
- Preserve callback order and call-time injection for `release_room_visit_task`, `record_room_visit_experience`, `record_cleaning_window_skip`, and `cleaning_window_open`.
- Keep the `world.services` import-bound names and the flat compatibility facade resolving to the new functions/result types. No caller should need to know about `visit_choices`.
- Leave Run lock, transaction, fencing, revision, boundary completion, event-sequence ownership, and final refreeze in the existing coordinator under ADR-0053.

No product behavior is being changed, so this JIT does not amend an ADR or add a product decision. Preserve [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0022](../../docs/decisions/0022-record-engine-owned-activity-outcomes.md), [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md), and [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md).

## Test and validation plan

- Do not add module-placement, import-shape, change-detector or duplicate tests. Existing end-to-end behavior assertions are the evidence for this pure code move; no behavior assertion is newly claimed.
- Run the complete `world.housekeeping.tests.test_room_visit_lifecycle` suite on the exact candidate. These assertions cover the moved choice operations and their caller-owned transaction/recovery behavior.
- Run Django system check, `makemigrations --check --dry-run`, compileall and Ruff on the changed Python modules, plus `git diff --check`.
- Obtain a fresh exact-diff review after source edits. Fix findings and repeat the applicable validation/review on the corrected head.
- Hand the reviewed owner commit to the manager for serial integration into PR #363. Do not create a per-batch PR or edit the manager branch. The manager owns combined review and hosted CI.

## Completed-artifact custody

The older `world-services-housekeeping-boundary-events-jit.md` describes moving `apply_room_visit_boundary_events` into `world.housekeeping.visits`; that code is already in the current integration base. The older cleaning-task JIT describes `_select_room_cleaning_task` moving to `world.housekeeping.task_choices`; that source is also present. Preserve both artifacts through this slice: they have inbound references from the housekeeping test-organization/workstream plans, and their durable outcome has not been reconciled in the manager-owned parent during this current-base handoff. Do not retire or rewrite either artifact as cleanup-only work. Report the verified source outcome to the manager for parent-plan reconciliation.
