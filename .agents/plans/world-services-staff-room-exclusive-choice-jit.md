# Staff-room exclusive allocation choice JIT

Status: Draft for exact-plan review
Exact owner base: `606f01fbc01df06fcf08fc3df2a8c77ec82aaf5f`
Current main: `9ca062fbc5092b74cb126509557bb93deccf4618`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective and scope

Move only the existing `StaffRoomOfferOption` accept/decline branch and `StaffRoomReleaseOption` branch from `world.services._apply_boundary` into `world.reception.exclusive_room_choices`. Keep `_apply_boundary` as the caller-owned Run/Boundary coordinator and preserve the service compatibility and callback surfaces. This changes code ownership only; do not change staff-room policy, option generation, models, routes, payloads, evidence, event order, or runtime behavior.

Keep `StaffAccommodationRequestOption` and `StaffRoomTimeSharingRequestOption` in `world.reception.inquiry_choices`, `StaffRoomCoallocationOption` in `world.reception.coallocation_choices`, and `StaffRoomTimeSharingOption` in `world.reception.time_sharing_choices`. Do not combine ordinary exclusive allocation/release with co-allocation or temporary handover. Do not move room option generation, receptionist queue work, task claims, sleeping-place selection, or proposal/expiry lifecycle.

## Source and ownership map

At exact owner base `606f01f`:

- The `StaffRoomOfferOption` branch locks the persisted offer and validates owner, accommodation inquiry purpose, pending status, deadline, and selected room. Acceptance rechecks the designated vacant room and competing allocation, stores `ACCEPTED` or `UNAVAILABLE`, records its causal outcome event, optionally creates the exclusive allocation with the existing `_assign_staff_room_sleeping_place` callback, and adds owner-only outcome Evidence. Decline stores `DECLINED` and its distinct outcome event/Evidence.
- The `StaffRoomReleaseOption` branch locks the owner, exact allocation, and active sleep. It rechecks staff role, allocation room and source sequence, physical departure, awake state, and existing fatigue threshold; then writes the release event and owner-only Evidence. If the grant has a sleeping-place slot, it cancels that holder's pending time-sharing proposals through `_finish_staff_room_time_share`, increments the slot generation, and deletes the exact grant.
- Both branches run inside `_apply_boundary`'s existing Run/Boundary transaction, locks, fencing, revision validation, generic `DECISION_APPLIED` handling, sequence allocation, decision/history persistence, and receipt completion. The two operations create domain-specific event/Evidence in the current order before the generic coordinator finishes the boundary.
- Existing callbacks `_assign_staff_room_sleeping_place` and `_finish_staff_room_time_share` stay in `world.services` and are passed at the current lookup point. The new module must not import `world.services`.
- Existing persisted coverage is in `world.test_reception_service.ReceptionServiceJourneyTests` and `ReceptionPersistenceContractTests` for accepted/declined/unavailable offers, privacy, stale/cancelled/deadline responses, observation-cap expiry, and competing acceptance; `world.test_services.StaffRoomReleasePersistenceTests` covers exact grant removal, owner-only causal outcome, stale generation, cross-Run cause, and sleeping-owner rejection. These are behavior tests of the actual coordinator path; do not add a module-placement test or a duplicate assertion.

Relevant accepted decisions are [ADR-0042](../../docs/decisions/0042-exclusive-staff-room-allocation-and-sleep.md), [ADR-0044](../../docs/decisions/0044-voluntary-staff-room-release.md), [ADR-0045](../../docs/decisions/0045-consent-based-staff-room-coallocation.md), and [ADR-0047](../../docs/decisions/0047-temporary-staff-room-time-sharing.md). Preserve their distinction between informed exclusive allocation, voluntary owner release, consent-based co-allocation, and explicit temporary handover.

## Implementation and acceptance

Use a small typed result to return the current event sequence, offer-specific event kind where applicable, option payload, and retry owner codes to the coordinator. Inject the existing assignment and proposal-finish callbacks. Preserve each exact query lock, status/error, causal source, event payload and actor, owner-only Evidence value, sleeping-place generation update, grant deletion, and generic post-branch coordinator order.

The acceptance evidence is the existing persisted test set above plus the service and relevant projection tests. No new behavior test is required unless the current-base audit finds a real externally observable coverage gap; any new test must prove the actual route and fail for the specific behavior mutation. Run the focused affected suites and normal local validation, then obtain fresh exact-diff review against this candidate base and hand reviewed commits to the manager for the next rolling PR. Do not create a per-batch PR.

Stop if preservation requires changing who may accept/release, any event or Evidence contract, room or sleeping-place ownership, callback timing, transaction/event ownership, or the separate co-allocation/time-sharing semantics. Report the exact conflict instead of selecting new behavior.
