# D1 Incomplete-History Staff-Work Acceptance

## Goal and base

Prove the accepted incomplete-history obligation shape enters ordinary D1 staff-work eligibility and, when a different eligible worker accepts it, starts a new full-duration attempt without exposing the previous worker's private activity state. Base: exact `main@a33d90af59ad47d5aa9a4e0ec40058c746cefcca`.

This is a behavior slice, not a change to housekeeping demand or rollover. It may expose a concrete D1 defect; only then should production behavior change, within the ownership described below.

## Persisted contract and ownership

Session 2's accepted carry-forward shape is one existing unresolved cleaning `StaffTask` retained as `AVAILABLE` with `owner=NULL` and updated availability/expiry facts. The prior owner's `Activity` remains terminal `INTERRUPTED` history. It is not resumed or rewritten for the next worker. The cutoff carry event uses existing `staff_task_available`, reason `unfinished_paused_attempt_carried_forward`, outcome `unfinished_obligation_retained`, task and prior Activity IDs, and causal linkage to the persisted `activity_interrupted` event. The exact task and event fields remain owned by Session 2's housekeeping lifecycle operation.

The current D1 path must consume this shape through the existing caller-projected owner view. `world.services` projects available tasks to the decision owner, including service duration from the configured staff-work definition; it includes a paused task only for its own current owner and uses that owner's interrupted service remainder only for RESUME. `world.staff_work.options` applies the same role, owner, knowledge, route, access, schedule/break, expiry, interruption, and existing-owned-task rules as for other available work. `world.staff_work.task_choices.apply_staff_work_task_choice` revalidates scope/current task state and, for ACCEPT, creates a new Activity using configured service duration. RESUME remains restricted to a PAUSED task owned by the same person.

Session 3 owns D1 option visibility and task-choice behavior. Session 2 owns persisted carry-forward state and housekeeping event production. The test must not call or modify Session 2 package code; it seeds the persisted contract shape and exercises the real D1 packet/application path. Do not edit `world/test_services.py`, Run advancement, engine, or runtime delivery.

## Observable acceptance

1. Seed an unresolved guest-room-cleaning task as `AVAILABLE`, unowned, and inside its current validity window, alongside the old owner's retained `INTERRUPTED` cleaning Activity and a task-available event causally linked to the interruption. Freeze a D1 packet for a different on-shift housekeeper who knows and can reach the room, has staff access, fits the service duration in the schedule, and has no conflicting active task. The real frozen packet contains the normal bounded room-cleaning ACCEPT option with the task in its candidate IDs.
2. The new housekeeper's packet and selected option contain no prior worker identity, Activity identifier, interrupted stage, or remaining-duration detail. No packet for another person is created by this test, and the assertion is scoped to the decision owner.
3. Apply the frozen accepted option through `_apply_boundary`. The task becomes claimed by the new worker. The old Activity stays `INTERRUPTED`, with its owner, remaining seconds, stage and identity unchanged. Exactly one distinct new running staff-work Activity is attached to the task and new worker, with `duration_seconds == configured service seconds`; if travel applies, `remaining_seconds` represents the first travel leg, otherwise it equals the full service duration. It is never initialized from the old Activity's remainder.
4. Existing D1 tests continue to cover role/job, unknown or unreachable target, schedule/break fit, existing paused ownership/interruption, and ordinary category-option bounds. The audit found no direct staff-work target-access negative; add a focused `world.test_rules` case proving the same available cleaning-task projection is suppressed when the known, reachable target excludes staff access. Do not collapse these independent gates into the journey test.
5. Existing Session 2 tests remain the authority for rollover persistence/event semantics. This test's fixture states the carried result, it does not claim to prove the rollover writer.

## Test scope and validation

The frozen journey belongs in `world/test_staff_offers.py` under `StaffTaskOfferPacketTests`, using its real packet and `_apply_boundary` path. The access negative belongs in `world/test_rules.py` within `test_guest_room_cleaning_is_suppressed_when_the_room_is_unknown_unreachable_or_inaccessible`. Reassess the existing cleaning tests in both files; retain distinct observable contracts, and remove nothing unless redundant assertions are shown to cover the same owner-visible behavior. Do not edit `world/housekeeping/**` or `world/test_services.py`.

Run the frozen journey against current code. If it fails, classify whether the fixture violates ordinary eligibility or demonstrates a real D1 defect. Apply a targeted temporary mutation that would reuse the old Activity's remainder for the new acceptance and show the full-duration assertion fails, restore source, and rerun green. Apply a separate temporary mutation bypassing the target-role access check and show the new access-negative assertion fails, then restore source and rerun green. No provider/model call, live Run, or Run advancement is part of this slice; freezing/applying a persisted test boundary is required test behavior.

Run the new journey, the focused staff-work eligibility and access tests in `world.test_rules`, and directly related frozen packet/application tests in `world.test_staff_offers`; then run Django checks and `git diff --check` as applicable. Obtain a fresh read-only exact-diff review before handoff.

## Artifact custody

The earlier `.agents/plans/d1-staff-work-option-generation-jit.md` describes the completed extraction already present in the base: `world.staff_work.options` owns the ordered option projection and `world.rules` retains the general composition/frozen packet boundary. It has no inbound links in this base. Delete that completed JIT with this first substantive successor change; preserve all still-active or future capability plans. Do not alter the active Session 2 housekeeping lifecycle plan.

## Stop conditions

Stop and revise this plan if the persisted S2 contract differs from the `AVAILABLE`/unowned task plus retained terminal interrupted Activity described above, if the D1 journey requires changing Session 2 persistence/events or Session 1 orchestration, or if current eligibility cannot be preserved without changing product semantics. A failure to expose task state to a person who is otherwise ineligible is correct suppression, not a regression. No provider/model work or operational simulation is authorized by this slice.
