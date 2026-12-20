# Reception service start and timeout operations JIT

Status: the exact-plan review PASS on base `e26e86bb2227afd12e2818b9517cd01f688a8f01` authorized implementation; owner implementation, focused tests, static checks and exact-diff review passed on that base. Refresh/reconciliation and revalidation against manager candidate `776dea759cdc09f8450951b04126175ad10abb06` are in progress.
Exact refreshed integration base: `776dea759cdc09f8450951b04126175ad10abb06` (PR #363 candidate); source implementation originated from reviewed base `e26e86bb2227afd12e2818b9517cd01f688a8f01`.

## Objective and boundary

Extract the two persisted reception request transition phases in `advance_run` that start a queued service or time out an unanswered queued request. The block begins with sorted `SERVICE_STARTED` events and ends after the sorted `REQUEST_TIMED_OUT` events, before `SERVICE_COMPLETED` response delivery. It is one reception-owned lifecycle responsibility in a new `world/reception.service_execution` module. The service coordinator retains the Run transaction, event ordering relative to arrival and completion, event sequence ownership, and final application of affected-person sets.

## Current source contract

For service starts, the coordinator sorts by `(time, request_id)`, locks the persisted request, and validates queue-front order, remaining service capacity, exact linked task/status/owner, receptionist role and on-shift schedule, worker location, and request deadline. A valid start changes only request status and `service_started_at`, then adds the worker to affected and independently-affected sets. A stale transition raises `DecisionError("stale_reception_service_start", ...)` before subsequent phases.

For queued-request timeouts, events sort by `(time, request_id)`. The persisted request is locked and stale/non-due rows are skipped. The source timeout event must already be persisted. The operation marks the request timed out, cancels any still-open travelling/working task activity and writes the causally linked cancellation event, expires and clears the task owner/offer fields, writes requester-only timeout Evidence, and returns the requester as affected/independently affected. Preserve the exact query order, lock scopes, conditions, event and evidence fields, update fields, and start-before-timeout phase order.

Move only these start and timeout loops. Keep the `SERVICE_COMPLETED` block and its domain-specific road report, staff-room offer/coallocation, time-sharing, response, privacy and inquiry-resolution behavior in the coordinator for a separate source-grounded slice. Do not change policy or task state beyond the current checks and writes.

Pass current service collaborators at call time when the new module needs them, including the service-patched `staff_duty_context` helper and `OPEN_ACTIVITY_STATUSES`. Pass the reception location and schedule break windows explicitly. Do not import `world.services`. Keep any test monkeypatch lookup in the module where it currently occurs. Return an explicit immutable result of affected and independently-affected person codes plus whether any timeout events were present; the coordinator uses that event-presence flag to preserve the existing follow-up task-availability call even when all timeout rows are stale and skipped. Do not mutate coordinator sets from the domain module. If a timed-out task object is already present in the coordinator's `tasks` map, preserve the current in-memory object updates as well as ORM writes so later phases observe the same state.

## Product and runtime constraints

- ADR-0037 remains Proposed. Preserve the current configured capacity and service behavior; this is not a capacity change or evidence of natural demand.
- Preserve ADR-0010/0030 typed receptionist eligibility and duty rules. Do not add an off-shift exception, forced work, access grant or generic staff policy.
- The engine remains the source of service-start/timeout events. The Run coordinator keeps one transaction, SQL/lock/event owner, event causality, ordering and rollback boundary under ADR-0053/0058.
- Do not merge a timeout with a same-time service start; preserve the current starts-first then timeouts execution order.

## Existing behavior evidence

`world/test_reception_service.py` already covers queued request timeout at persisted deadline (`ReceptionEngineBoundaryTests.test_queued_request_times_out_at_its_persisted_deadline`), reception service queue arrival to owner delivery (`ReceptionServiceJourneyTests.test_seeded_inquiry_reaches_queue_service_and_owner_delivery`), and FIFO single/two-slot start behavior (`ReceptionPersistenceContractTests.test_only_fifo_front_request_gets_the_single_available_reception_task` and `test_one_and_two_slots_start_fifo_services_with_distinct_on_shift_receptionists`). Preserve these tests as extraction coverage. Add a test only if exact source review finds a genuine gap in the existing start/timeout behavior assertions; do not add a module-placement/change-detector test.

## Validation and handoff

After exact-plan PASS, run `world.test_reception_service` as the before-change baseline, implement the module and coordinator call at the same phase boundary, then run the same full module and Django system check, migration drift check, compileall, and `git diff --check`. Obtain fresh exact-diff review against the final owner head. Before integrating, refresh/reconcile against any preceding reception-arrival batch that lands in PR #363 and rerun the affected tests if the service callsite changed. Hand owner commits to the manager for serial integration into the rolling accumulation PR; do not open a per-batch PR or edit the manager branch.

Session 3 confirmed its active source assignment does not include `SERVICE_STARTED`, `REQUEST_TIMED_OUT`, `SERVICE_COMPLETED`, or their tests. Refresh the exact source/caller map after the arrival batch lands, then proceed if the service-start and timeout block remains as described. Stop if preserving exact event order, transaction ownership or the current reception/shift contract requires a product or schema change. Report the concrete condition rather than moving completion or broader Run orchestration into this slice.
