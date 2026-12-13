# Stage 2d: voluntary release of a staff room JIT

**Roadmap:** Stage 2, staff, rooms and hotel services.
**Branch:** `codex/stage2-staff-room-release-impl`.
**Base:** `main@2ac587295d6bbece9977461fb4059be8856409b9` (after Stage 3 route-baseline JIT PR #157).
**Status:** Owner approved ADR-0044 in chat on 2026-12-13. Exact-main JIT reviews passed at `a368043` against `main@2195b3e0`, `b3f06f26` against `main@eefe83fd` and `ed77b034` against `main@2ac58729`. PR #157 changed only the Stage 3 route-baseline JIT and does not overlap Stage 2 source seams. ADR-0044 remains Proposed on main until the implementation PR records its accepted status.
**Goal:** Let an owner voluntarily return their own exclusive staff-room grant to available stock after they are rested and have left the room, without automatic release, transfer, sharing, or notification to other people.

## Accepted behavior

The accepted durable boundary is in [ADR-0044](../../../docs/decisions/0044-voluntary-staff-room-release.md). The current main source still retains run-long grants until this implementation merges.

A release choice is owner-only and available at an existing natural decision boundary when the person:

- is staff and has an active `StaffRoomAllocation`;
- is not asleep and is physically outside the allocated room; and
- has fatigue below the current sleep-offer threshold.

Applying the choice atomically removes the active grant and emits a source-linked `staff_room_released` event. The owner receives `staff_accommodation_outcome={"outcome":"room_released", "room_code":...}`. The event does not create a decision for any other person, notify a receptionist, assign the room, or wake a sleeper. The room can be offered only through the existing reception flow after current occupancy and allocation checks pass. The former owner must make a new eligible request if they later need accommodation.

## Source and test seams

- `world/models.py::StaffRoomAllocation` is the current active-grant authority. Its causal allocation event sequence is the grant-generation identity. Freeze that value in the release option and require an exact match at apply; owner and room equality alone cannot distinguish a stale choice from a later same-owner/same-room regrant. Assess whether deleting the active row while preserving allocation/release WorldEvents is sufficient for audit; do not add a release-history table without evidence that the event record cannot satisfy replay and inspection.
- `world/codex.py` defines `StaffAccommodationEventName`, the owner-scoped release option and the `DecisionPacket.options` union. Current contract is version 35; add contract version 36 while retaining compatibility with supported version 35 packets. Carry the allocation event sequence in an internal `PersonState` field excluded from serialized state, then freeze it on the release option; option models are persisted for apply but provider input contains only the choice ID and criteria, not the token. `world/decision.py` must map the typed option to owner-facing criteria and constrain the selected option. Update the packet contract's explicit description for the owner's accommodation outcome to include release without exposing the allocation to anyone else.
- `world/rules.py::build_options` is the likely eligibility point. Keep the release choice grounded by the owner's own grant, physical absence, awake state, and current fatigue. Do not inspect or reveal other occupants, allocations, needs, or room demand.
- `world/services.py::_person_state` must load only the person's active allocation and causal event sequence. Derive `is_asleep` from that person's current `RUNNING` sleep Activity; queued or completed sleep does not mean asleep. Both values are internal and excluded from serialized person state. The frozen release option retains its positive allocation event sequence. A serialized DecisionRequest round trip therefore reloads without the internal person token but still retains the option token; packet validation compares generations when the internal token is present, while apply-time database validation is authoritative after reload.
- `world/services.py::_apply_boundary` is the atomic decision boundary. Under the run transaction, lock and recheck the owner, active grant row, room code, causal allocation event sequence, current running sleep Activity, physical absence and fatigue. Delete only that exact grant generation; write one source-linked release event and owner-only evidence atomically. Never trust an `is_asleep` value reloaded from the frozen packet. Do not add the owner to `retry_person_codes` or otherwise create a new decision merely because the grant was released.
- `world/services.py::_snapshot` and `serialize_run` should continue to derive active grants only from current allocation rows. Do not add the room to another person's packet or make release a passive wake trigger. Stage 7's serializer-only PR #155 is merged at `3d37ecbe`; its `serialize_run` hunk does not overlap `_person_state` or `_apply_boundary`.
- `world/test_rules.py::StaffAccommodationAndSleepEligibilityTests`, `world/test_decision.py`, and focused reception/service integration tests cover eligibility, packet compatibility, frozen-packet serialization/reconstruction with the option token retained, stale apply, owner-only event/evidence, replay reconstruction, no wake/offer to others, and later ordinary reoffer. Confirm exact class/test placement after refreshing source.
- Update ADR-0044 to Accepted, its index, ADR-0042 consequences, Stage 2 design, roadmap and feature map in the implementation PR. Keep other Stage 2 items pending.

## Acceptance evidence

- Failure-first rules tests prove eligibility and suppression while asleep, while in the room, at or above the fatigue threshold, without a grant, and for guests. Prove each new test fails when its eligibility condition is deliberately broken, then restore.
- A service-backed privacy test seeds another staff member's active room allocation, builds the decision owner's packet, and proves the other person's room and generation token do not create a release option or enter that packet. This cannot be proven by a rules-only test because `build_options` receives only the decision owner's state.
- A persisted integration test proves release removes only the owner's grant, preserves the original allocation event, records exactly one causal release event and owner-only outcome, and survives snapshot reconstruction. Reconstruct the frozen decision packet from its serialized database value and confirm apply still matches the option's event sequence against the current allocation row.
- A reachability/liveness test proves a later eligible staff accommodation request can be offered the released room through the ordinary reception path. It must not prove availability by directly inspecting allocation state alone.
- A privacy/no-wakeup test proves no other person receives release evidence, a new decision request, or an automatic offer because someone else released the room.
- A stale-boundary or concurrent-apply test proves a repeated release cannot delete another owner's grant or a replacement grant for the same owner and room. The replacement has a distinct causal allocation event sequence; prove the test fails if exact generation matching is removed.
- No migration is expected if the WorldEvent plus immutable source-linked owner evidence is sufficient audit history. Verify run reconstruction and replay before retaining this assumption; reassess and explain any migration need if persisted allocation history is required.
- Keep the current no-sharing and no-time-sharing policy. If the option or event requires a contract version change, add compatibility tests for the current supported prior version.

## Coordination and sequencing

- Session 1 owns five isolated dinner-study databases; do not query or modify them. Coordinate before edits to `world/rules.py` or `world/services.py` if study evidence prompts a kitchen-capacity code fix. This release slice requires no provider/model calls.
- Session 7's serializer-only PR #155 is merged at `3d37ecbe`; PR #156 updated only its docs disposition. Its `serialize_run` change is separate from the Stage 2 `_person_state` and `_apply_boundary` seams. After Stage 1 PR #158, Session 1 confirmed its next work is run-only, with no planned `world/decision.py` or provider-catalog edit and no active/imminent provider request. It will keep its five study databases under its ownership; do not inspect or modify them. Stage 2 does not use inference.
- This deterministic slice needs no provider/model calls. Use only this worktree's new owned MySQL project after exact JIT review. The prior Stage 2 project volume has been removed; do not reuse another session's database.
- The first `worktree-setup --apply` attempt failed because Docker reported `all predefined address pools have been fully subnetted`. Inspection found the closed prior Stage 2 project had no container/listener but retained its unused project network and tagged volume. The owner/user-authorized `worktree-remove --apply` cleared only that verified project, after which the ordinary helper setup succeeded for this worktree. Use `tools/run.py worktree-setup --apply` and the matching `worktree-remove --check/--apply` command bus for this project's lifecycle; do not create a manual DB, use broad pruning, or reuse another session's DB/network. If pool exhaustion recurs after verified stale-project cleanup, Session 4's scoped fallback is a scratch Compose overlay defining only `networks.default.ipam.config[].subnet`, passed by a scratch Python wrapper that replaces `worktree_environment._compose` while invoking the same `tools/run.py` command bus. Select a new CIDR only after checking every Docker network IPAM config and Windows IPv4 routes/addresses, and use the same overlay for cleanup. No tracked Compose/helper change is required for this slice.

## Gates

1. Confirm the user's acceptance of ADR-0044 (complete: explicit approval in chat on 2026-12-13).
2. Refresh `origin/main` (done at `2ac58729`) and pass exact-main JIT review before service edits (passed at `ed77b034`). Stage 4 PRs #153/#154 and Stage 3 PR #157 changed only Stage 3 JITs. Stage 1's five isolated databases remain under its ownership and its immediate work is run-only. Stage 7 PR #155 merged its serializer-only change; `_person_state` and `_apply_boundary` remain clear.
3. Implement only the accepted release boundary. Add behavior-breaking tests before source changes, then run focused MySQL, API/contract and migration checks on a uniquely owned database.
4. Obtain a fresh independent exact-head code review and green required checks before PR merge. Fast-forward main before selecting another Stage 2 item.

## Checklist

- [x] Confirm migration 0049 and offer-expiry behavior are integrated through PR #146.
- [x] Read current ADR-0042, Stage 2 design, roadmap and active `StaffRoomAllocation`/offer paths.
- [x] Obtain user acceptance of ADR-0044; record its Accepted status with implementation.
- [x] Refresh current main to `eefe83fd` and establish isolated implementation branch/worktree.
- [x] Coordinate with Session 1; its current work is run-only and does not touch release eligibility. Confirm with Session 7 that PR #155 changes only `serialize_run` and is merged; do not overlap its hunk.
- [x] Prior exact-main JIT review passed at `a368043` against `2195b3e0` after PR #156; review covered internal sleep derivation, packet round trip, owner privacy and project-scoped setup/cleanup.
- [x] Refresh current main to `eefe83fd`, obtain fresh exact-main JIT review at `b3f06f26`, and confirm Stage 7's service serializer edit is disjoint from `_person_state` and `_apply_boundary`.
- [x] Refresh JIT and obtain final exact-main review against `2ac58729` after PR #157, including the resolved Session 1 source-scope check.
- [x] Add service-backed owner privacy, grant-generation, running-sleep and no-wakeup tests before service implementation; mutation-check the generation and actual reception-reoffer behavior.
- [x] Implement owner grant/sleep derivation and exact live-state release validation without a schema migration.
- [x] Verify owner-only causal event/evidence, no automatic redecision, cross-run cause rejection, and later room reoffer through the existing reception service path.
- [x] Run the focused MySQL suite, migration autodetection, py_compile and diff-check on the isolated worktree.
- [x] Refresh the branch onto latest main `2ac58729` and rerun focused MySQL, migration-autodetection, compile and whitespace checks.
- [ ] Publish the implementation branch for an exact-head independent code review, address findings, and meet required checks before PR merge.
