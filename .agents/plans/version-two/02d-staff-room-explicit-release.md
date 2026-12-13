# Stage 2d: voluntary release of a staff room JIT

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Branch:** `codex/stage2-staff-room-release`.
**Base:** `main@990fe077f4ebf99c43d80a2329d3f2b6e7db4cba` (refreshed after Stage 4 PR #151).
**Status:** Proposed behavior, planning only. Do not change source until the user accepts proposed ADR-0044 and the exact implementation base is independently reviewed.
**Goal:** Let an owner voluntarily return their own exclusive staff-room grant to available stock after they are rested and have left the room, without automatic release, transfer, sharing, or notification to other people.

## Proposed behavior

The proposed durable boundary is in [ADR-0044](../../../docs/decisions/0044-voluntary-staff-room-release.md). Until the user accepts it, the existing run-long grant behavior remains authoritative.

If accepted, a release choice is owner-only and available at an existing natural decision boundary when the person:

- is staff and has an active `StaffRoomAllocation`;
- is not asleep and is physically outside the allocated room; and
- has fatigue below the current sleep-offer threshold.

Applying the choice atomically removes the active grant and emits a source-linked `staff_room_released` event. The owner receives `staff_accommodation_outcome={"outcome":"room_released", "room_code":...}`. The event does not create a decision for any other person, notify a receptionist, assign the room, or wake a sleeper. The room can be offered only through the existing reception flow after current occupancy and allocation checks pass. The former owner must make a new eligible request if they later need accommodation.

## Source and test seams

- `world/models.py::StaffRoomAllocation` is the current active-grant authority. Assess whether deleting the active row while preserving allocation/release WorldEvents is sufficient for audit; do not add a release-history table without evidence that the event record cannot satisfy replay and inspection.
- `world/codex.py::PersonState`, `DecisionOption`, and the `DecisionPacket.options` union define the owner-scoped typed choice. The current decision contract is version 35; add the next contract version if this option changes the packet schema.
- `world/rules.py::build_options` is the likely eligibility point. Keep the release choice grounded by the owner's own grant, physical absence, awake state, and current fatigue. Do not inspect or reveal other occupants, allocations, needs, or room demand.
- `world/services.py::_apply_boundary` is the likely atomic decision boundary. Recheck ownership, current room, location and fatigue under the run transaction, delete only the selected owner's active grant, and write the source event plus owner-only evidence atomically.
- `world/services.py::_snapshot` and `serialize_run` should continue to derive active grants only from current allocation rows. Do not add the room to another person's packet or make release a passive wake trigger.
- `world/test_rules.py::StaffAccommodationAndSleepEligibilityTests`, `world/test_reception_service.py`, and `world/test_services.py` are candidate tests. Confirm exact class/test placement after refreshing source.
- Update ADR-0044, ADR-0042/index, Stage 2 design, roadmap and feature map in the implementation PR only after the proposal is accepted. Keep the Proposed status until acceptance.

## Acceptance evidence if approved

- Failure-first rules tests prove eligibility and suppression while asleep, while in the room, above the fatigue threshold, without a grant, for guests, and for a different owner's grant.
- A persisted integration test proves release removes only the owner's grant, preserves the original allocation event, records exactly one causal release event and owner-only outcome, and survives snapshot reconstruction.
- A reachability/liveness test proves a later eligible staff accommodation request can be offered the released room through the ordinary reception path. It must not prove availability by directly inspecting allocation state alone.
- A privacy/no-wakeup test proves no other person receives release evidence, a new decision request, or an automatic offer because someone else released the room.
- A stale-boundary or concurrent-apply test proves a repeated release cannot delete a replacement or another owner's allocation.
- No migration is expected if the WorldEvent is sufficient audit history. Reassess before implementation and explain any migration need.
- Keep the current no-sharing and no-time-sharing policy. If the option or event requires a contract version change, add compatibility tests for the current supported prior version.

## Coordination and sequencing

- Session 1's Stage 1 dinner JIT is separate. Confirm its current branch and source status before edits to `world/rules.py` or `world/services.py`.
- Session 7 is preparing a run-detail `serialize_run` signal and frontend playback slice. Keep the release path in option application and persistence; refresh and coordinate exact hunks after that PR merges.
- This deterministic slice needs no provider/model calls. Use a new owned MySQL worktree DB only if implementing after acceptance; do not reuse the retained Stage 2 volume without checking the local simulation operations runbook and owner identity.

## Gates

1. Obtain user acceptance or revision of proposed ADR-0044. A plan review alone does not accept the behavior.
2. Refresh `origin/main`, identify current Stage 1/7 hunks, and request exact-main JIT review before source edits.
3. Implement only the accepted release boundary. Add behavior-breaking tests before source changes, then run focused MySQL, API/contract and migration checks on a uniquely owned database.
4. Obtain a fresh independent exact-head code review and green required checks before PR merge. Fast-forward main before selecting another Stage 2 item.

## Checklist

- [x] Confirm migration 0049 and offer-expiry behavior are integrated through PR #146.
- [x] Read current ADR-0042, Stage 2 design, roadmap and active `StaffRoomAllocation`/offer paths.
- [ ] Obtain user review of proposed ADR-0044 before implementation.
- [ ] Refresh exact main and coordinate Session 1/7 source scopes before writing the implementation branch.
