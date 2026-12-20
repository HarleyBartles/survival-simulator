# Staff-room co-allocation choice extraction JIT

Status: Draft for exact-base review
Base: `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective

Move the `StaffRoomCoallocationOption` choice branch and its deferred approval finalizer from `world.services._apply_boundary` into `world.reception.coallocation_choices`. Preserve current persisted behavior and every established `world.services` lookup. This is an internal extraction only: no model, schema, API, option, consent, capacity, or simulation policy changes.

## Source boundary

At this base, `_apply_boundary` resolves a co-allocation choice in its `StaffRoomCoallocationOption` branch around line 2789. The branch locks and validates the private delivered recipient and pending request, checks captured holders and requester eligibility, records a holder decline or acceptance, and checks unanimous approval against current grants and room capacity. On unanimous valid approval, it defers creating the requester's allocation until after the generic `DECISION_APPLIED` event is persisted. The finalizer near line 3219 creates that allocation with the generic applied event as its cause and closes the proposal as approved.

Move these operations together into `world.reception.coallocation_choices`:

- `apply_staff_room_coallocation_choice(...)` performs the existing branch's locked validation and persisted response writes, and returns a small immutable result containing any pending approval.
- `finalize_staff_room_coallocation_choice(...)` handles only the currently deferred approval after the caller creates the generic applied event. It receives that event and the existing callbacks needed to allocate a sleeping place and finish the proposal.

Keep the `DECISION_APPLIED` event creation, its private-safe generic payload, event sequence ownership, `DecisionRequest` status write, history/revision/receipt handling, and Run/Boundary transaction and lock ownership in `_apply_boundary`. The operation module must not import `world.services`.

Preserve the current `world.services` lookup points by passing `_coallocation_holders_match`, `_coallocation_requester_is_eligible`, `_finish_staff_room_coallocation`, and `_assign_staff_room_sleeping_place` into the extracted operation/finalizer. Existing callers of the finish and assignment helpers outside the choice path remain unchanged. Search the full repository for imports and patch targets before editing; if a target requires a callback at its current lookup site, keep that lookup in the coordinator and pass it explicitly.

## Behavior contracts

Preserve the accepted rules in [ADR-0042](../../docs/decisions/0042-exclusive-staff-room-allocation-and-sleep.md), [ADR-0045](../../docs/decisions/0045-consent-based-staff-room-coallocation.md), and [ADR-0047](../../docs/decisions/0047-temporary-staff-room-time-sharing.md):

- Only the captured current holder set receives a private response opportunity; stale holder/allocation generations cancel the proposal.
- A response is valid only for a delivered, still-pending recipient before its persisted response deadline.
- Decline, requester ineligibility, stale holder state, unavailable room, or consumed capacity cannot create a partial allocation.
- Acceptance creates the requester allocation only after the generic applied event exists, and that event remains the allocation's causal event.
- Room and holder details, request identifiers, and accept/decline actions remain absent from the generic applied-decision payload and visible only through the existing owner-scoped update rows.
- A pending proposal does not reserve room capacity. Unanimous approval rechecks requester eligibility, room identity/designation/capacity, current active grants, and the captured holder set under the existing Run transaction.
- Event order, statuses, timestamps, row locks, exception codes/messages, rollback behavior, and post-boundary decision/history writes remain unchanged.

## Behavior evidence and validation

Existing real-caller behavior coverage is in `world/test_staff_room_coallocation.py`:

- `test_decline_is_private_and_aggregate_reaches_requester_only_at_later_boundary`
- `test_unanimous_single_holder_approval_grants_one_entitlement_then_discloses_room`
- `test_changed_holder_generation_after_delivery_cancels_frozen_acceptance`
- `test_changed_holder_generation_before_delivery_suppresses_proposal`
- `test_ratio_run_does_not_deliver_pending_coallocation_even_with_six_staff_rooms`
- `test_run_completion_closes_undelivered_request_without_holder_packet_or_grant`
- deadline, observation-cap continuation, and cross-Run generation cases in the same test module

`world/test_services.py::test_terminal_completion_rolls_back_coallocation_updates_on_failure` patches `world.services._finish_staff_room_coallocation` and proves the choice transaction rolls back. Preserve that patch point through the injected callback and rerun this test. Do not add a placement/import-shape test. Add a behavior assertion only if a demonstrated failing mutation exposes a real gap in these caller-path tests; prove the failure before restoring the behavior.

Run the focused co-allocation, staff-room release/time-sharing, and service-boundary suites after the extraction; run the full Django suite with `--parallel 4` before final handoff as required for Django source changes. Also run `manage.py check`, migration drift, compile/lint checks for changed Python, `git diff --check`, and exact-base owner review. No live Run/provider/model work is in scope.

## Custody and handoff

Keep this child JIT and the active workstream plan until the source batch and its promoted ownership/compatibility outcomes are delivered together. Hand the reviewed commits to the manager for rolling PR #360 integration; do not open a separate PR or modify the manager-owned shared branch. The final handoff must give exact base and owner commit(s), focused/full validation, fresh independent exact-diff PASS, and any validation limits. Refresh the source map and rerun affected checks if the base changes before integration.
