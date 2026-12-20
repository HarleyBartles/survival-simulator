# Housekeeping room-visit choice application extraction JIT

Status: source-grounded child JIT for the active Session 2 hotel-operations workstream. Exact manager-owned PR #357 base is `ed20c46bedaaf0d6031361763c008b41d5de7923`. The preceding party-meal, meal-wait and entrance-information batches are integrated at that head. This slice is a behavior-preserving continuation within PR #357, not a new goal, PR or product policy.

## Boundary and ownership

Move the two room-visit decision application branches and their immediately related request-resolution loop from `world.services._apply_boundary` into operations in the existing `world.housekeeping.visits` module:

1. `RoomVisitAccessOption` applies the expired-request housekeeper's `USE_KEY` or `LEAVE` choice.
2. `RoomVisitResponseOption` applies one guest's private `ALLOW`, `REFUSE` or `IGNORE` response.
3. The `touched_room_visits` loop resolves each affected request after the boundary responses have been applied, including refusal, unanimous permission and a closed cleaning-window outcome.

These operations complete the durable room-visit lifecycle already represented by `RoomVisitRequest`, `RoomVisitResponse`, `Activity`, staff task state and causal events. Keep them in `world.housekeeping.visits`; retain the existing `world.housekeeping_visits` and `world.services` import/lookup facades.

`_apply_boundary` remains the caller and owner of the Run/Boundary unit of work, Run-first and Boundary locks, fencing/revision checks, transaction, command receipt, generic decision event/history, final boundary state and commit. The moved operations may keep the existing room-visit/response row locks and write domain-specific events, evidence and activity/task state inside that transaction. Return only the currently coordinator-owned effects: next event sequence, retry person codes, touched request codes, activity-history causes, and option payload/event information. Do not add a generic dispatcher, new transaction helper or independent commit.

Keep room-visit request creation, arrival/deadline materialization, passive timeout, room-visit projections and guest option generation in their current owners. This slice does not alter how an arrival creates a request, how `advance_run` expires it, or how a person's decision packet is frozen.

## Current source and test evidence

- `world/housekeeping/visits.py` already owns request creation, room-visit participant Evidence, cleaning-window skips and task release. It imports models, codex/evidence types and scenario constants, but not `world.services`; the new operations can remain one-way package dependencies.
- `world/housekeeping_visits.py` is the legacy facade. `world.services` binds `_record_room_visit_experience`, `_release_room_visit_task`, `_release_cleaning_task`, `_record_cleaning_window_skip` and `_cleaning_window_open` from it. Preserve those public/private compatibility names and keep their call-time injection available to operation helpers.
- The choices are in `_apply_boundary` around the current source region near lines 3600-3975. `touched_room_visits` is accumulated during per-person response handling and resolved in sorted request-code order after the boundary's decisions. Preserve this ordering and keep `advance_run`'s room-visit arrival/deadline code outside the slice.
- `world.test_services.StaffWorkOpportunityTests` already exercises the service/UoW path: `test_expired_shared_room_packet_says_permission_was_not_granted_without_revealing_answers`, `test_work_key_entry_records_occupancy_only_in_the_housekeepers_knowledge`, `test_work_key_entry_to_room_now_empty_starts_timed_cleaning`, `test_room_visit_response_at_exact_deadline_is_rejected`, `test_room_visit_boundary_failure_rolls_back_earlier_responses_and_events`, `test_room_visit_request_interrupts_only_present_guests_and_freezes_private_choices`, and `test_all_occupants_allowed_is_a_housekeeper_only_aggregate_result`. `test_housekeeping_replacement_cancels_pending_offer_and_room_visit` covers cancellation by the neighboring demand lifecycle. `PersonalActivityExperienceTests.test_room_visit_knock_records_the_interrupted_guest_experience_before_freezing_response` covers the arrival/request source path.

The existing tests already cover privacy, per-owner response, explicit occupancy observation, key entry and leave, refusal and unanimous permission, deadline staleness, task/activity outcomes, causal history and atomic rollback. Keep these as service-level integration tests because they prove the extracted operation still runs through `_apply_boundary`'s transaction. Do not add a module-placement or code-shape test. Add a behavior test only if exact implementation review identifies a real gap in these externally observable contracts; if one is added, demonstrate that it fails for the targeted behavior mutation and passes after restoration.

## Contracts to preserve

- A guest response is private and tied to the responding person and causal decision. `IGNORE` is not permission; `REFUSE` or an expired/mixed response set does not disclose individual answers or prove room occupancy.
- `USE_KEY` rechecks live occupancy. If occupied, only the housekeeper receives the owner-scoped occupancy observation, the visit/activity is cancelled and the task is released. If empty, the visit resolves and the existing cleaning activity starts with its original duration/timer transition. `LEAVE` cancels the visit/activity, releases the task and offers the housekeeper a retry.
- Only unanimous `ALLOW` starts cleaning, and only while the existing cleaning window is open. A refusal records the existing aggregate permission-not-granted outcome and releases work. A unanimous response after window close retains the existing skip/release behavior.
- Preserve current stale-choice error code and exact deadline rule (`deadline_at <= run.simulation_time` is stale), request/response row locking, task/activity field updates, event names, payloads, actor sets, causal event/decision links, sequences and ordering.
- Preserve owner-scoped Evidence predicates and values, activity-history causes, retry-person selection, `touched_room_visits` sorted resolution order, event-sequence increments and final `decision_applied` payload composition.
- Keep all writes inside the caller's Run UoW so a later invalid response rolls back earlier decisions/events in the same boundary.

## Validation and handoff

Fresh exact-plan review passed against base `ed20c46bedaaf0d6031361763c008b41d5de7923` before source edits. The three room-visit application/resolution operations are now implemented in this owner candidate, while the existing facades and UoW owner remain. `world.test_services.StaffWorkOpportunityTests` passed 53/53; `manage.py check`, `makemigrations --check --dry-run`, `compileall` for changed Python modules and `git diff --check` passed. Fresh read-only exact-diff review against the same base passed with no findings. The exact PR #357 state was read back as OPEN/DRAFT at head `ed20c46bedaaf0d6031361763c008b41d5de7923` before handoff. Commit this reviewed batch and hand it to the manager for sequential integration. Do not create a separate PR or edit the shared PR branch. After integration, refresh the broad workstream to the new shared head before selecting the next responsibility.
