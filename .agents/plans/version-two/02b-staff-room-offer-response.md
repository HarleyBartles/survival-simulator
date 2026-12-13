# JIT: Staff room offer response expiry

**Roadmap:** Stage 2, follow-up to the merged staff accommodation/sleep slice.
**Branch:** `codex/stage2-accommodation-outcome-closure`.
**Base:** `main@adca6b0fd41be62782d20355ce799464caa28aca` (PR #127 merged).
**Scope:** Close only the unanswered delivered staff-room offer lifecycle. This plan does not add room sharing, time-sharing, allocation release, alarms, new communication channels, manager/deputy coverage, room-service charges, or calibration.
**Design and constraints:** [Stage 2 design](../../../docs/v2/hotel-accommodation-sleep-and-coverage.md), [V2 invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), ADR-0037/0038/0042 and the merged [staff accommodation JIT](02-staff-accommodation-and-sleep.md).

## Problem and exit

PR #127 persists a delivered `StaffRoomOffer` as `pending` until its owner accepts or declines. The offer has no deadline or expiry status, so choosing another activity can leave it pending indefinitely and keep later accommodation requests suppressed. Explicit decline, a receptionist finding no room, and a queued request timing out are already distinct outcomes. An unreachable reception suppresses the request option because no feasible route exists; it must not fabricate a request or a timeout.

Close this slice when a delivered offer has a finite simulated-time response window; an offer accepted before its deadline grants the exclusive room as today; at its deadline an unanswered offer becomes a durable, source-linked `no_response` outcome; and explicit decline, unavailable room and queue timeout remain distinct recorded outcomes. If no feasible route to reception exists, no request is created; this feasibility boundary is not an owner-observed outcome or event. Any owner-visible explanation of inaccessible reception remains pending unless separately modeled and evidenced. Expiry must be deterministic across reconstruction/restart, must not wake or force a sleeping staff member, and must not reveal anyone else's room, occupancy, response or sleep state. A later ordinary decision may reconsider the service if the person's own conditions still support it. This closes one accommodation lifecycle gap only; Stage 2 remains open.

## Policy proposal for review

- Add a typed per-run `staff_room_offer_response_seconds` setting, default **900 simulated seconds**. This is an initial finite policy candidate, not a calibrated human response time. Keep it separate from `reception_wait_max_seconds`, which measures time waiting for service, and from `reception_service_seconds`.
- Freeze the computed deadline (`offered_at + setting`) when the offer is created. Persist it on the offer so inspection, replay and changed future defaults cannot alter an existing run's deadline.
- An offer is actionable only while `simulation_time < expires_at`. At the exact deadline, the expiry phase runs before decision freezing/application; equality is expired. A choice frozen before expiry but applied at/after expiry is stale and cannot allocate the room. `responded_at` continues to mean an actual owner decision and stays null for an expired/no-response offer; `expires_at` and the expiry event record when it lapsed.
- Expiry is a passive recorded outcome. It does not add the owner to the decision-wakeup set, interrupt an activity, wake a sleeper, imply refusal, reserve/release a sleeping place, or automatically repeat a request. Owner-scoped evidence is available at the owner's next natural decision.

## Implementation boundaries

1. Add the typed duration to run creation/configuration, validation, API serialization and inspection. Reject non-positive values. Preserve defaults for runs created through existing API paths.
2. Add the durable deadline and `EXPIRED` terminal state to `StaffRoomOffer`; enforce that `PENDING` and `EXPIRED` offers have `responded_at IS NULL`, while `ACCEPTED`, `DECLINED` and `UNAVAILABLE` require an actual response time. Use the next migration after current `origin/main` and any active PR migrations. Session 1 currently planned a Stage 1 per-run meal-window migration; re-fetch main and coordinate the exact migration number before creating a migration.
3. Reconstruct pending offer deadlines in the engine from persisted values. Emit one deterministic `staff_room_offer_expired` event at the exact deadline. If acceptance/deadline share a logical time, expiry wins. No wall-clock timer or provider wait may affect simulation time.
4. Persist expiry atomically with the boundary, set terminal offer status, leave `responded_at` null, and record the lapse at `expires_at`; create owner-only experienced `staff_accommodation_outcome={outcome: no_response}` and exclude the outcome from other people's packets/evidence. Do not create evidence for a bystander.
5. Keep the existing flow distinctions: `room_no_longer_available` is an explicit accepted stale offer; `declined` is an explicit owner response; `timed_out` means a queued reception request exhausted its wait patience; `no_response` means a delivered room offer expired without an owner choice. An inaccessible route suppresses the request option and creates no request/event; do not present it as owner-observed evidence. Evaluate a separate owner-visible accessibility explanation later only if a grounded perception/source contract is defined.
6. Update the Stage 2 roadmap and feature-map accommodation row to report what is merged, this slice's disposition, and remaining work. Correct the stale main status left by PR #127 (roadmap still calls it draft/pending). Preserve sharing/time-sharing, explicit release, late-sleeper/handover, external wake stimulus, manager/deputy coverage, channels, room service and calibration as pending.

## Scope coordination and overlap

- Session 1's Stage 1 pre-dinner plan lists `world/models.py`, `world/codex.py`, `world/scenario.py`, `world/bootstrap.py`, `world/rules.py`, `world/services.py`, `world/engine.py`, `world/restaurant_seating.py`, `world/views.py`, API and tests. Those are shared hot files. This plan may be reviewed now, but implementation in overlapping source files waits for Session 1's exact PR merge or explicit function/hunk coordination, then refreshes from main and re-enters exact-head review.
- Expected Stage 2 source seams are `StaffRoomOffer` in `world/models.py`; the run snapshot in `world/services.py::_snapshot`; SimPy deadline ordering in `world/engine.py::advance_to_next_boundary`; event/status/evidence persistence in `world/services.py::_apply_boundary`; and offer serialization in `world/services.py::advance_run` / the relevant run serializer. Session 1's run-schedule work also expects call-site changes in `advance_to_next_boundary`, `_apply_boundary` and `advance_run`. Treat all three as overlapping until inspected after its edits; do not edit unrelated code in those functions.
- Session 4's Stage 3 route baseline uses existing run-detail API and a separate DB/API. It does not report source edits to the accommodation service. Preserve its resources and ask before changing shared API projections.
- Stage 1 expected migration `0048` after merged `0047`; verify actual `origin/main` and any intervening migrations before selecting our migration number.
- The worktree owns only its helper-created DB project/volume. Do not inspect, migrate, restart or clean other sessions' resources. No model/provider call is required.

## Review and validation gates

- Before implementation: independently review this exact JIT against current main, especially whether 900 seconds is an acceptable explicit candidate, expiry-first tie semantics, passive delivery, run/API contract coverage, response-versus-expiry timestamps and exact Stage 1 overlaps. Resolve findings and publish the reviewed plan commit.
- Before implementation: refresh from main after Session 1's overlap merges, confirm the migration chain, then review changed source paths and this plan against that exact head.
- Add failure-first behavior coverage for a pending offer that expires, an acceptance strictly before expiry, equality/late stale application, persistence/reconstruction without duplicate expiry, and privacy/no-wakeup. Prove each new negative test fails when its intended guard or event is removed. Cover explicit decline, no-room, queue timeout and inaccessible route as separate outcomes using existing tests where those already prove behavior.
- Run the focused rules/engine/service/API/MySQL tests and migration checks for the touched contracts. Validate migration on this worktree's uniquely identified DB only. Do not use any preserved run or other session's DB.
- Update this checklist only from direct evidence. Require a fresh independent subagent review of the exact final base-to-head diff and green required checks before PR merge. Refresh the main checkout after merge before selecting another Stage 2 slice.

## Checklist

- [x] Confirm current Session 1/4 branch, file, migration, DB and provider ownership. Session 1's pre-dinner source work overlaps the planned engine/service call sites; implementation is sequenced after its short PR. Session 4's Stage 3 source and resources are isolated.
- [x] Obtain fresh independent exact-plan review; resolve findings and commit the JIT. PASS at `7cdc787d0afe4aa485cf0be8109d8211e0429798`.
- [ ] Refresh from latest main after overlapping Stage 1 work and recheck migration order.
- [ ] Implement only the finite staff-room offer response expiry lifecycle.
- [ ] Prove expiry/acceptance/tie/restart/privacy behavior with failure-first focused tests.
- [ ] Run focused validation and migration checks on this worktree's owned database.
- [ ] Update Stage 2 roadmap/feature-map status without claiming Stage 2 completion.
- [ ] Obtain fresh independent exact-head review and merge PR when required checks are green.
