# Housekeeping room-visit boundary application JIT

Status: Exact-plan review PASS
Exact owner base: `47ececef6105cf5d14ce2f64aa8f4d57a6d78d92`
Current main: `9ca062fbc5092b74cb126509557bb93deccf4618`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective and scope

Move only the room-visit arrival and response-deadline event application block from `world.services.advance_run` into `world.housekeeping.visits`. Keep `advance_run` as owner of the Run unit of work, event persistence order, boundary snapshot, task/activity dictionaries, Run revision/fence and commit. This is a code-ownership change only. Preserve current cleaning/access behavior, event and Evidence contracts, timing, task ownership, rollback and replay behavior.

The existing room-visit choice work in `world.housekeeping.visits` handles request creation, private responses, access choices and touched-visit resolution. The selected block immediately follows restaurant/kitchen event application in `advance_run`, where it turns persisted engine arrival/deadline events into the corresponding housekeeping domain state. It is cohesive with the existing package and is the exact responsibility the earlier room-visit choice JIT left in the coordinator.

Do not change daily demand generation or rollover in `world.housekeeping.demand`; cleaning-window rules; option generation; room-visit response choices; cleaning task selection; EngineRuntime scheduling; public API/projections; or any kitchen source. Do not add a generic operation or event framework.

## Source and ownership map

At owner candidate `47ececef` (current main plus the preceding reviewed staff-work and exclusive-room-choice owner commits), `advance_run` performs the following after persisting the engine boundary's event rows and applying kitchen outcomes:

- It maps persisted `RoomVisitEventName.ARRIVED` rows by activity ID and service-local `WorldEvent` rows of kind `DEADLINE_REACHED` by request ID.
- For each engine arrival, it resolves the existing activity/task/person objects and calls the `world.services.create_room_visit_request` service wrapper. That wrapper is `transaction.atomic`, remains a compatibility lookup, and delegates to the existing `world.housekeeping.visits._create_room_visit_request`. If a visit is created, only its private response-owner codes are added to both affected sets; the task is refreshed from the database afterward, including when no visit was created.
- For each deadline event, it locks and validates the pending request at its exact deadline, marks the visit expired, interrupts the waiting-access activity, pauses the claimed cleaning task and updates the in-memory task dictionary. It requires the persisted deadline event, writes the causally linked activity-interruption event, records owner-scoped `PERMISSION_NOT_GRANTED` experience, and adds only the requester to the affected sets.
- The block executes inside `advance_run`'s existing Run-owned transaction and at its current position before terminal activity-experience recording and task bulk update. The coordinator keeps engine event persistence, revision/fencing, event sequence, later eligibility/refreeze and commit ownership.

The extracted operation may return only the accumulated affected owner codes, or a small typed result carrying those codes. Pass `event_rows`, the already loaded persisted boundary event rows, `result`, `tasks`, `activities`, `people_by_code`, and the existing service callbacks explicitly. Do not import `world.services` from `world.housekeeping.visits`. Preserve the service callback lookup and nested transaction behavior for visit creation and the existing record-experience callback.

## Shared runtime needs and distinct domain rules

Cooking and room cleaning both use Run-owned `EngineRuntime`, persisted `StaffTask` ownership, `Activity` time/route progress, deterministic same-time settlement, causal events, restart reconstruction and the same fenced SQL boundary. These are shared runtime requirements for future SimPy work.

Kitchen preparation separately owns `MealRequest`, `MealPreparation`, `MealCookSlot`, per-order timers, FIFO slot refill, pause/takeover and ready/burn/retry reconciliation. Housekeeping separately owns daily 06:00 demand selection and missed-task history, private room-visit responses, access decisions, response deadlines and cleaning-start/skip outcomes. Cleaning work uses the generic task/activity timer after consent/access; it does not have per-order preparation slots. Preserve this distinction. This extraction does not alter daily rollover or introduce a shared operation abstraction.

## Behavior contracts and coverage

Preserve:

- Arrival event lookup by activity identity and exact callback invocation order.
- Deadline lookup from persisted boundary rows, exact `deadline_at == run.simulation_time` check, and silent ignore for a visit that is no longer pending or whose deadline differs.
- `PENDING -> EXPIRED`, clear `active_task`, `WAITING_ACCESS -> INTERRUPTED`, pause the claimed task, preserve the activity's existing stage/wait reason, clear its `open_token`, and set its due time to the current simulation time.
- Causal linkage from the persisted deadline event to the activity interruption and private requester-only `PERMISSION_NOT_GRANTED` Evidence.
- Affected/independent person code sets, task dictionary synchronization and database refresh after arrival.
- Position of the operation relative to engine event persistence, meal outcome application, terminal activity experiences and task bulk update.

Existing real-coordinator coverage includes `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_simpy_room_arrival_freezes_only_the_present_guests_before_cleaning`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_advance_at_closing_time_records_and_releases_late_room_arrival`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_final_room_consent_after_closing_is_preserved_without_cleaning_start`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_reconstructed_runtime_expires_pending_room_visit_once`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_empty_room_at_arrival_starts_timed_cleaning_without_a_visit_request`, `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once`, and `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events`. Audit the full current class before editing. Do not add module-placement or duplicate tests. Add a behavior test only if that audit finds a concrete externally observable coverage gap, and prove any new assertion fails under the corresponding targeted mutation.

## Validation and handoff

Run the named persisted boundary tests, the complete `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests` suite, and the remaining `StaffWorkOpportunityTests` suite on the exact candidate, plus Django check, migration drift check, compileall and whitespace validation. If parallel clone setup fails, classify that separately and use the same owned test DB serially only after confirming the runner is terminal; do not drop schemas ad hoc. No schema/API change, Run/provider/model call or engine behavior change is in scope.

Obtain fresh exact-plan review before source edits, then fresh exact-diff review after implementation. Hand clean reviewed commits to the manager for sequential integration into the rolling accumulation; do not create a per-batch PR.

## Decision references

Preserve [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md), [ADR-0022](../../docs/decisions/0022-record-engine-owned-activity-outcomes.md), and the separate kitchen demand/preparation rules in [ADR-0029](../../docs/decisions/0029-durable-demand-backed-meal-service.md) and [ADR-0034](../../docs/decisions/0034-independent-meal-preparation-slots.md). Run ownership and reconstruction remain under [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md).
