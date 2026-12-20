# Reception staff-room time-sharing support operations JIT

Status: fresh independent exact-plan review PASS on exact base `4313e956578069a2aaf3d18d2608273028a4d974`; source edits may proceed within this boundary.
Exact integration base: `4313e956578069a2aaf3d18d2608273028a4d974` (local rolling PR #363 candidate after PR #362 main `24f22bd1ce7190bb258e6068c2951d96e681beec`).

## Objective and boundary

Move the existing staff-room time-sharing support operations from `world.services` into a cohesive `world.reception.time_sharing` domain module. Keep the historical `world.services` function names as compatibility wrappers. The existing `world.reception.time_sharing_choices` module remains the owner of frozen choice application and transfer finalization.

The bounded operation family is:

- `_staff_room_time_sharing_contexts`: build each person's relay context and close stale requests when the persisted slot allocation no longer matches the frozen generation/event identity.
- `_assign_staff_room_sleeping_place`: choose the next unallocated logical sleeping-place slot under the existing caller-owned transaction and row lock.
- `_time_share_requester_is_eligible`: validate the current schedule interval, staff role, fatigue threshold, no existing allocation, and owner-scoped policy knowledge.
- `_queue_staff_room_time_share`: create a proposal and holder consent only after the persisted reception response has been delivered, choosing deterministically by proposal count, room code and slot ordinal.
- `_finish_staff_room_time_share`: persist a terminal request state, release its reservation and cancel only nonterminal consent rows.
- `_time_share_holder_matches`: verify the active holder allocation against the frozen run, slot generation and source event identity.

Do not change ADR-0047 consent, privacy, interval or explicit-handover semantics. Do not change room allocation, coallocation, sleep, Run transaction, sequence/event or decision-receipt ownership. Do not add SimPy behavior, shared abstractions, schema or API changes.

## Source and compatibility evidence

At the exact base, the six service helpers occupy `world/services.py` near lines 236-432. The existing `world.reception.time_sharing_choices` applies an owner decision and finalizes consent/transfer inside the service-owned transaction; it receives `finish_staff_room_time_share` and `time_share_holder_matches` callbacks from `world.services`.

Other service callsites use the support helpers while assembling decision context, creating/finalizing room and coallocation choices, handling reception delivery, and expiring/staling requests. Keep all these callsites and their lookup targets unchanged. Each compatibility wrapper must resolve and pass collaborators at call time so existing patches of `world.services._queue_staff_room_time_share`, `_finish_staff_room_time_share`, `_assign_staff_room_sleeping_place`, and related names continue to affect the same path. The new module must not import `world.services`.

The operation is inside existing Run-owned transactions where callers already hold the relevant locks. Preserve each current `select_for_update` boundary and query order; do not add or remove transaction scopes, locks, writes, event/evidence rows or sequence increments. Keep per-person context limited to the owner-scoped request phase and approved handover details in ADR-0047.

## Existing behavior coverage

`world.test_staff_room_time_sharing.StaffRoomTimeSharingLifecycleTests` covers reception delivery before proposal creation, duty-window eligibility, deterministic least-proposed slot selection, generation-stale closure, private holder/requester packet context, explicit holder/requester consent, handover, successor release, exact deadlines, observation-cap continuation and run-completion cleanup. `world.test_staff_room_coallocation` covers the shared slot-assignment callback. Retain these tests and patch targets in place; add a test only if exact review finds a concrete uncovered behavior gap rather than merely asserting the new module location.

ADR-0047 is the active contract and amends ADR-0045. ADR-0042 retains exclusive allocation and personal-use boundaries. ADR-0010/0030 keep task/role eligibility separate from room access and consent. ADR-0053/0058 retain one Run-owned SimPy environment and SQL-authoritative operations; this slice is a behavior-preserving module move only.

## Validation and handoff

Before source edits, obtain fresh independent exact-plan PASS on this file and exact base. Then move only the six named helper bodies, preserving the `world.services` compatibility functions and collaborator lookup behavior. Run the complete existing time-sharing and coallocation behavior test classes, Django system checks, migration drift, compileall and diff validation in the owner worktree. Review the exact implementation diff independently. Hand the JIT and source commit(s) to the manager for serial integration into the rolling accumulation; do not edit the manager branch or create a per-batch PR.

If source review shows a helper is already fully owned elsewhere, or moving the support operation would require changing ADR-0047 behavior or the Run/service transaction boundary, retain that exact helper and report the source-based reason instead of widening the slice.
