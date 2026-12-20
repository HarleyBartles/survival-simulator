# Reception arrival and queue persistence operations JIT

Status: exact-plan and exact-diff reviews PASS on this exact base; implementation and owner validation are complete.
Exact integration base: `4ea495d11bf3466db089256267c298b34e2e9e18` (PR #363 candidate).

## Objective

Move the reception request-arrival persistence operation from the Run advancement coordinator into a reception-owned application operation, while preserving service compatibility and all current persistence/event behavior. This is a domain extraction only. It does not change reception capacity, queue policy, staffing, timeouts, service choices, or API behavior.

## Exact source boundary

In `world/services.py`, `advance_run` currently processes `ReceptionServiceEventName.REQUEST_ARRIVED` items after scenario inquiry prompt persistence and before service-start reconciliation. The block:

1. sorts arrivals by `(time, activity.created_sequence, str(activity_id))`;
2. validates the same-Run open inquiry, the owner’s location at reception, the question-to-role mapping, and absence of an existing queued/in-service attempt;
3. resolves the persisted arrival event for the activity;
4. captures current queued/in-service requests in FIFO order, calculates observed busy/queue-ahead values and the patience-derived deadline;
5. persists `ReceptionServiceRequest`, then the causal `REQUEST_QUEUED` event, then updates the arrival event payload with the request code;
6. updates the coordinator’s affected-person sets; and
7. after all arrivals, exposes the FIFO reception work task and propagates its eligible staff codes to affected, independent and work-review sets.

Move those operations into `world/reception/arrivals.py` as one cohesive operation with an explicit result carrying affected people and reception work-review people. The service coordinator retains its outer Run transaction/lock/fence, invokes the operation at the same point in the event sequence, and applies returned codes to its existing sets. Pass helper callbacks at call time for `reception_wait_seconds`, `_reception_desk_appears_unavailable`, and `_ensure_front_reception_service_task`; keep collaborator lookup at `world.services` so existing patch targets remain valid. Keep the service-start block following the extraction in place.

The coordinator calls the operation on ordinary advances that contain no reception arrivals too. Preserve that no-arrival path without requiring a `reception` location; the operation must not dereference or query through the optional location unless the arrival list is nonempty. Existing room-offer-expiry journey tests exercise advances without a reception location.

Do not import `world.services` from the domain module. Keep validation order, query and sort order, request sequence generation, deadline arithmetic, `REQUEST_QUEUED` payload and sequence, arrival-event payload update, exception types/codes, task availability timing and set membership unchanged. No nested transaction or extra lock is added. Do not combine same-time requests or alter how each subsequent arrival observes earlier persisted requests in that same batch.

## Ownership and evidence

- The Run transaction, lock/fence, generic event rows and event-sequence ownership remain in `advance_run`/the current Run coordinator.
- `world.reception.service_queue` remains the owner of service task slot/FIFO calculations. The extracted arrival operation calls it through the service callback after persisting the batch.
- `world.reception.inquiry_choices` remains the owner of the person’s frozen inquiry decision. This operation begins only after the engine has persisted the physical arrival event.
- ADR-0037 is Proposed; preserve the implemented behavior and do not alter capacity semantics. ADR-0053/0058 keep one Run-owned runtime and SQL boundary owner. Reception service queue/arrival semantics remain domain-specific, not a generic operation framework.
- Existing behavior coverage is in `world/test_reception_service.py`: `test_seeded_inquiry_reaches_queue_service_and_owner_delivery`, `test_guest_choice_creates_a_queue_request_only_after_engine_arrival`, `test_owner_can_leave_and_reenter_behind_a_new_queue_arrival`, and FIFO/capacity cases around `test_request_queue_sequence_is_unique_within_its_run`, `test_only_fifo_front_request_gets_the_single_available_reception_task`, and `test_one_and_two_slots_start_fifo_services_with_distinct_on_shift_receptionists`.
- Keep these behavior tests as the extraction gate. Add a test only if review identifies an actual uncovered behavior contract; do not add a module-placement/change-detector test.

## Validation and handoff

After exact-plan PASS, the existing `world.test_reception_service` baseline passed 56/56. The operation is implemented and the suite passes 56/56 after the move, including the no-reception-location path. Django system check, migration drift check and compileall pass; run final diff validation and obtain fresh exact-diff review before handing the owner commit to the manager for serial integration into the rolling accumulation PR. Do not create a per-batch PR or edit the manager-owned branch.

Stop if preserving the same transaction/event order or callback lookup requires a change to reception product behavior, persisted/API schema, or Run ownership; report the concrete conflict rather than widening the slice.
