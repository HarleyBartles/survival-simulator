# Reception staff-room expiry application JIT

Status: fresh exact-plan review PASS at integration base `67955ed16c1ad086e808522d75f29b9ab28a5e38` / JIT candidate `d5067c73`. Owner implementation is refreshed at `46adebd5`; the three focused suites pass 81/81 on this base. Django check, migration drift check, Ruff on the new module, compileall and diff-check pass. Fresh final exact-diff review PASS on owner head `c6aa373eed242f393fa906c14e0ba6676796ec41`.
Exact integration base: `67955ed16c1ad086e808522d75f29b9ab28a5e38` (manager-owned PR #363 candidate).
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md).

## Objective and boundary

Move the three contiguous staff sleeping-arrangement expiry loops from `world.services.advance_run` to a dedicated `world.reception.expiries` operation, preserving their current order and behavior:

1. `staff_room_coallocation_expired` response deadline handling.
2. `staff_room_time_share_consent_expired` and `staff_room_time_share_interval_expired` handling.
3. `StaffAccommodationEventName.ROOM_EXPIRED` handling for an exclusive staff-room offer.

Keep the operation inside the current Run-owned transaction. `advance_run` remains responsible for Run/Runtime lock, revision and fencing checks, engine result order, persisted event construction, the completion/delivery loop, task refill, observation-window pause/return, command receipt and runtime reconciliation. The extracted expiry operation must not create a transaction, lock a Run, assign event sequences, create public/global expiry events, call a provider, or own a SimPy runtime.

## Exact source and test map

At current PR #363 head `67955ed1`, the loops remain in `world/services.py::advance_run` around lines 3215-3290. They follow persistence of engine and notice events and precede observation-window-end handling and the later party-meal/inquiry/service operation processing. Keep this exact phase and loop order. Do not move the adjacent `SERVICE_COMPLETED` request-delivery loop or the shared reception-task refill; Session 3 owns the completed-service response delivery operation.

The coallocation loop locks a delivered `StaffRoomCoallocationRecipient` matching the request, deadline and current simulation time, marks it expired, then invokes `_finish_staff_room_coallocation` to close the request. The time-sharing loop locks either the delivered consent matching its persisted response deadline or the active proposal matching its interval end, then updates the consent where applicable and invokes `_finish_staff_room_time_share`. The room-offer loop resolves the already-persisted expiry-event sequence from `room_offer_expiry_sequences`, locks a pending matching `StaffRoomOffer`, marks it expired, loads the persisted expiry event and writes the owner's no-response Evidence. Existing stale/missing-event errors are part of the behavior.

The exact `254f9e57..67955ed1` PR delta extracts `SERVICE_COMPLETED` delivery into `world.reception.service_delivery` and changes that later callsite in `advance_run`. It does not alter these three expiry loops or the following shared task refill. This current task remains disjoint from Session 3's delivered-response work.

Keep `world.services._finish_staff_room_coallocation` and `_finish_staff_room_time_share` as callback boundaries resolved at the callsite and passed explicitly. These names preserve the current wrapper/patch surface. `world.reception.coallocation` and `world.reception.time_sharing` already own the domain transition helpers. The new module must not import `world.services`.

Existing behavior coverage exercises the real `advance_run` path:

- `world.test_staff_room_coallocation.StaffRoomCoallocationPacketTests.test_delivered_response_deadline_becomes_one_exact_engine_expiry`.
- `world.test_staff_room_coallocation.StaffRoomCoallocationPacketTests.test_engine_expiry_persists_without_global_event_or_forced_packet`.
- `world.test_staff_room_coallocation.StaffRoomCoallocationPacketTests.test_deadline_tied_to_exclusive_observation_cap_waits_for_explicit_resume`.
- `world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests.test_delivered_consent_expires_at_exact_deadline_without_public_event`.
- `world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests.test_exact_observation_cap_defers_consent_expiry_until_explicit_continuation`.
- `world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests.test_exact_observation_cap_defers_interval_expiry_and_then_persists_it`.
- `world.test_reception_service.ReceptionServiceJourneyTests.test_expired_room_offer_records_owner_outcome_without_waking_sleeping_owner`.
- `world.test_reception_service.ReceptionServiceJourneyTests.test_room_offer_expiry_at_persisted_observation_cap_waits_for_resume`.

These cases cover persisted deadlines, exact-time application, no public event or forced packet, owner-scoped Evidence, no allocation, stale observation-cap pause/resume, and single persistence. Do not add import-shape or code-location tests. Add behavior coverage only if a real contract gap is found and prove it fails when that behavior is broken.

## Contracts to preserve

- Preserve the exact order of the three event-family loops, their input iteration order, all query filters/locks, current-time checks, stale error codes/messages, terminal statuses and callback order.
- Preserve the existing expiry event sequences already recorded in `room_offer_expiry_sequences`; do not allocate another event or expose an offer id, room or holder in a public event.
- Preserve owner-only no-response Evidence for exclusive room offers, linked to the already-persisted expiry event, with the current predicate, value, kind, source, learned time and effective time.
- Preserve time-sharing interval and consent state transitions and `finish` callback behavior, including any proposal finalization and owner update writes.
- Preserve all mutations within `advance_run`'s existing transaction so any exception rolls back event, evidence and offer/consent/request changes together.
- Do not change deadline, pause/resume, response, privacy, allocation, coallocation, time-sharing, API/schema or Run behavior. Do not claim a new ADR decision or study result.

## Implementation and validation

After fresh exact-plan review PASS, extract only these loops into `world.reception.expiries`, with explicit inputs for `current_run`, `result`, `room_offer_expiry_sequences`, and the two finish callbacks. Keep the original call at the same location in `advance_run` and leave the completed-service response delivery and task-refill code untouched. Avoid a generic event dispatcher or abstraction.

Run the focused `world.test_staff_room_coallocation`, `world.test_staff_room_time_sharing`, and relevant `world.test_reception_service` expiry cases on the exact candidate. Run applicable Django checks, migration drift check, compile/static checks for changed modules and `git diff --check`. Obtain fresh exact-diff review. Fix any findings and repeat relevant validation/review. Hand the reviewed owner commits to the manager for serial integration into rolling PR #363; do not create a separate PR or edit the manager branch.

## Architecture and ADR check

This is a behavior-preserving extraction under the existing Reception domain. Preserve accepted staff-room allocation and consent/time-sharing contracts in ADR-0042, ADR-0045 and ADR-0047, and the Run-owned SQL transaction/runtime boundaries in ADR-0053 and ADR-0058. No ADR status or design principle change is implied.
