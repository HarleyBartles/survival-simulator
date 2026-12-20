# Reception inquiry start and travel choice extraction JIT

Status: the reception inquiry start/travel batch is integrated in manager-owned PR #358 at shared head `5e08ec1de7dc86682da1f52b92eeb1699b0a4cbf`, based on main `7e30c03e1e3d757a15df103131e4acf73b0486d8`. The implementation began under the prior exact-plan review on PR #357 head `58fae021`; it was refreshed against `d42fa41b`, exact-plan and exact-commit reviewed, and validated with the focused 53/53 suite before integration. This child artifact remains retained through PR #358 merge under Completed Artifact Custody.

## Cohesive boundary

The existing owner branch, implemented under the prior exact-plan review on `58fae021`, extracts three reception inquiry start choices from `world.services._apply_boundary` into `world.reception.inquiry_choices`:

1. `StaffAccommodationRequestOption`: revalidate the staff owner's off-shift, fatigue, allocation/offer, policy-knowledge, reception route/knowledge/access conditions; persist the `INQUIRY_CREATED` event and typed accommodation `ReceptionInquiryNeed`; start the travel activity.
2. `StaffRoomTimeSharingRequestOption`: revalidate the time-sharing setting, off-shift and fatigue conditions, no personal allocation, policy knowledge, route/knowledge/access, and exact interval; persist the typed time-sharing inquiry and travel activity. It must not create a proposal or reserve a place. Existing delivery-driven proposal behavior remains in its current owner.
3. `ReceptionInquiryOption`: revalidate the guest's owned open inquiry, absence of queued/in-service attempt, matching question, current route, personal reception knowledge and guest access; start the travel activity for that existing inquiry.

These are the three D1-controlled ways that start a reception trip or turn an existing open inquiry into one. Keep them in the existing `world.reception` feature package. Keep `world.services` as the existing compatibility and boundary-dispatch surface while this decomposition is underway. Do not move reception queue creation at arrival, staffing, service slots, queue patience, response delivery, staff-room proposal creation or read projections.

## Historical source review at d42fa41b

The source map below records the exact-base review performed before this batch was integrated at PR #358 head `5e08ec1`. It is retained as design evidence and is not an active implementation or validation instruction.

- At exact pre-integration base `d42fa41b477b38686a368dfc84a1719f2544895c`, the reviewed branches in `_apply_boundary` were staff accommodation, time-sharing request and guest inquiry choices. The caller owns the Run/Boundary unit of work, Run-first and Boundary locks, fence/revision checks, generic `DECISION_APPLIED`, event and activity sequence coordination, activity history, refreeze/retry and command receipt. PR #358's source changes moved notice preparation and API/history projection ownership; the inquiry batch did not absorb those paths.
- The branch-specific dependencies are the current service lookups `route_between` and `_interrupt_for_decision`, plus `staff_duty_context` and `next_staff_shift_start` for the time-sharing eligibility. Inject them at the existing service lookup site so compatibility and test patch targets remain effective. Pass the current graph, duty/break data, typed constants and pressure thresholds explicitly. The domain module must not import `world.services`.
- Preserve the current optional activity interruption before the inquiry event and travel activity. When interruption occurs, it consumes one event sequence. The accommodation and time-sharing options then write exactly one `INQUIRY_CREATED` event, create one owner-linked typed need, and create one activity with the same `created_sequence`, route, route index, `TRAVEL`/`SERVICE` stage, start/due/remaining values and causal decision. The existing generic applied event remains after the branch. The guest `ReceptionInquiryOption` creates only its travel activity and option payload; it does not create a second inquiry event or inquiry row.
- Preserve stale error codes/messages and every live validation, including the capacity- and staffing-neutral route/role/access checks. ADR-0037 remains Proposed; this extraction must not change its capacity or staffing proposal. ADR-0042 and ADR-0047 continue to own the accepted accommodation/time-sharing semantics. ADR-0053 keeps RunRuntime/SQL ownership with the coordinator.
- The pre-integration review refreshed call graph, import bindings, test patch targets and package compatibility against `d42fa41b`. PR #358's API/history and notice changes were distinct from the inquiry branches; the integrated package retained the legacy service names and wrappers.

## Behavior coverage and validation recorded before integration

This is historical evidence for the batch integrated at `5e08ec1`, not a remaining execution checklist.

Existing persisted-path coverage includes:

- `world.test_reception_service.ReceptionServiceJourneyTests.test_off_shift_staff_may_choose_a_grounded_accommodation_request`, which applies the staff accommodation choice, proves a typed inquiry and travel activity, and advances the actual journey.
- `world.test_services.LockedDoorPersistenceTests.test_reception_request_hits_locked_door_and_only_owner_receives_outcome`, which applies a staff request and follows its actual travel into a locked crossing, and `test_reception_request_is_rejected_if_its_route_disappears_before_apply`, which proves stale route rejection has no inquiry, activity, event or Evidence side effects.
- `world.test_reception_service.ReceptionInquiryEligibilityTests` covers owner, open-need, knowledge, route, guest-access, interruptibility and frozen-question eligibility. `world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests` covers post-delivery proposal semantics and confirms proposals arise from persisted delivery; it does not apply the initial time-sharing request option.

The persisted-boundary test added for this batch closes the observed gap: it chooses an eligible `StaffRoomTimeSharingRequestOption` through `_apply_boundary`, asserts the typed inquiry and its selected decision's `INQUIRY_CREATED` event, verifies sequence, actors, location, question/source/target payload, and verifies the travel activity references that inquiry and decision with the expected route and activity sequence. It also asserts no `StaffRoomTimeShareRequest`, consent, or room reservation exists before reception delivery. The behavior test is included in the 53/53 focused result recorded below. No function-placement or import-shape assertions were added.

The three inquiry branches and persisted time-sharing behavior test were implemented under the prior exact-plan review on `58fae021`. On the refreshed `d42fa41b` candidate, the targeted reception/time-sharing/locked-door persisted suites passed 53/53; Django check, migration drift, compile/static checks, changed-plan link validation and `git diff --check` passed. Fresh exact-plan and exact-diff reviews passed before the manager integrated the batch at PR #358 head `5e08ec1`. There is no remaining inquiry-batch handoff; keep this artifact through PR #358 merge under Completed Artifact Custody.

## Exclusions

No route/option-generation policy, API/schema/model change, queue/service delivery change, capacity setting, new product semantics or ADR status change. No live Run, provider/model, study, shared worktree/database or runtime resource use. Owner-isolated Django testing remains BAU.
