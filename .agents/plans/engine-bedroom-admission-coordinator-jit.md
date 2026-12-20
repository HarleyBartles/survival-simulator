# Engine bedroom-admission coordinator extraction JIT

## Status and exact source

Source base: manager PR #358 head `45da6f46640c26a43c120515c1ccb2f0a8cd9b29`, based on main `7e30c03e1e3d757a15df103131e4acf73b0486d8`. Since `eb2ccfb5`, PR #358 moved additional HTTP endpoint, URL and test files into the accepted domain packages; it did not change `world/engine.py` or `world/test_bedroom_occupancy.py`. The current owner candidate carries the coordinator developed and validated through `eb2ccfb5`, then refreshed onto `45da6f46`; prior review/validation is historical. Obtain fresh exact-plan review against this PR head, then rerun the bedroom occupancy and engine behavior groups before handoff. The full serial suite passed 999/999 on `eb2ccfb5`; this PR delta has no engine/bedroom overlap.

The existing `world/test_bedroom_occupancy.py` behavior group already tests room capacity, stable same-time ordering, departures, zero-duration route closure, mixed-route deadlock avoidance, exposure order, staff-room access, and persisted owner-scoped failure evidence. This is a structural move of one engine responsibility; it does not alter room-access or occupancy policy.

## Selected boundary

`world.engine._engine_boundary_stream` remains the sole owner of the SimPy environment and process graph. Move the nested bedroom-arrival batch coordinator into a new engine-owned leaf, `world.engine_bedroom_admission`, as one cohesive `BedroomAdmissionCoordinator`:

- The coordinator owns a per-stream batch map keyed by `(boundary_time, room_id)`, schedules one same-time resolver process per batch on the caller's existing environment, queues candidates, and yields each candidate's completion event.
- Move `travel_reaches_destination_at_time` with the coordinator. It is used only by the resolver to account for other active travelers that can reach the room at this boundary, including trailing zero-duration route legs.
- Keep occupancy projection and route/event progression in `world.engine`: `_is_personal_room_occupant`, initial occupant collection, departure handling and actual arrival/event projection stay at their current sites. The coordinator receives the existing `personal_room_occupants` mapping and performs only the successful candidate's occupant-set insertion; it does not initialize, remove or otherwise project occupants.
- Keep activity-failure mutation/event assembly in the engine caller through a named callback supplied to the coordinator. The callback must retain the current `record_activity_change`, zero remaining duration, request/token clearing, typed failure payload, and event time. The coordinator decides only stable admission order and whether capacity admits the candidate.
- Keep the `work(activity)` activity process responsible for checking room permission, calling the coordinator after the route segment reaches its destination, and continuing to `queue_person_location` only after admission. Staff room visits remain excluded from personal-slot admission.

Use the existing explicit dynamic inputs: the existing `env`, `people`, `active` activities, current boundary time from `env.now`, each candidate's `location`, the caller's mutable occupant sets, the current event list for the existing no-progress signature (read-only), and the capacity-failure callback. Do not pass the broader state mapping or import `world.engine`, ORM/models, RunRuntime, services or bootstrap code. Do not introduce a generic scheduler, a second environment/runtime owner, durable reservation state, a new policy or a new package registry. A standalone engine helper module matches the current `world.engine_event_ordering` and `world.engine_arrival_exposures` internal boundaries; do not create a `world/rooms/` package for this engine-specific coordinator.

## Contracts to preserve

- Each candidate is admitted at most once and only for the same current boundary and destination room.
- Stable candidate priority remains `(person_id, str(activity_id))`, independent of SimPy insertion order and input list order.
- The resolver waits when an unqueued active traveler with an earlier priority is due to reach the destination, including zero-second trailing route legs. The existing bounded unchanged-wait guard and its failure message remain intact.
- A candidate is rejected only when the current projected personal occupant count has reached `occupant_capacity`. On success, its person ID is inserted once. A rejected entrant remains at its prior location and retains the current failed-activity event and cleared activity fields.
- Same-time departures already represented by the snapshot free their personal slot before admission. Staff-task visits, incompatible room assignment, and non-personal activities do not consume a personal room slot.
- The exact `EngineRuntime`, `advance_to_next_boundary`, boundary serialization, event/exposure ordering, interruption/resource logic and RunRuntime/SQL ownership remain unchanged.

## Existing behavior evidence

Use `world.test_bedroom_occupancy.BedroomOccupancyEngineTests` as the focused behavior group. Its existing tests reach the public `advance_to_next_boundary` path and cover:

- `test_full_personal_room_rejects_entry_at_the_real_route_arrival` for capacity failure at the actual route arrival and unchanged failure payload/location.
- `test_same_time_arrivals_use_stable_person_order_not_simpy_insertion_order` for deterministic winner selection under reversed input ordering.
- `test_persisted_in_transit_departure_frees_personal_slot_before_arrival` for departure-before-arrival occupancy.
- `test_same_time_batch_closes_over_zero_duration_route_segments` for candidate closure across a zero-duration trailing leg.
- `test_reciprocal_routes_with_positive_next_legs_do_not_wait_on_final_targets` and `test_mixed_zero_duration_routes_progress_without_cross_destination_wait` for progress and no cross-destination wait cycle.
- `test_mixed_cycle_keeps_bedroom_and_destination_exposure_orders` for interaction with the retained arrival/exposure phase.
- `test_staff_room_visit_reaches_full_bedroom_without_using_personal_slot` and the capacity-failure persistence tests for staff exclusion and privacy-safe owner-scoped evidence.

Do not add import-shape or snapshot-only tests. Before extraction, run the focused group and establish a meaningful failure-first mutation in the owner worktree: temporarily reverse the resolver's `(person_id, str(activity_id))` priority, run `test_same_time_arrivals_use_stable_person_order_not_simpy_insertion_order`, and confirm the asserted winner/rejection changes. Restore the ordering immediately and rerun the test green. If the chosen mutation does not fail for the intended ordering contract, stop and identify a different existing behavior assertion; add no redundant regression test. After extraction, confirm the same focused behavior group still passes.

## Validation and handoff

1. Obtain fresh exact-plan review of this JIT and parent-plan route against PR #358 head `45da6f46640c26a43c120515c1ccb2f0a8cd9b29`. Previous plan review and full validation at eb2cc are historical for this refresh.
2. The reversed-priority mutation failed on the intended winner/rejection assertion against the source-identical `7e30c03e` engine; focused bedroom tests passed 12/12 and full serial Django passed 999/999 on `eb2ccfb5`. Re-run the focused bedroom occupancy and engine behavior groups on `45da6f46` before handoff.
3. Move only the coordinator and its private same-time travel predicate. Keep the engine call site and compatibility surfaces unchanged; use a named failure callback rather than duplicating activity transition/event code.
4. Run `world.test_bedroom_occupancy` and the relevant `world.test_engine` behavior group on the exact current candidate. The full serial Django suite has already passed 999/999 at `eb2ccfb5`; the newer `45da6f46` integration delta is confined to endpoint/URL/test packaging and does not touch engine or bedroom behavior files. Run Ruff and `git diff --check` on the exact candidate. Do not persist baseline receipts or mutation artifacts.
5. Obtain a fresh-context read-only exact-diff review. Fix findings and repeat the exact review in this goal.
6. Hand the reviewed commit, exact base/head, validation and scope to the manager for serialized integration into PR #358. Do not edit or push to the shared integration branch.

Stop and retain the nested coordinator if the move needs to alter the tie rule, no-progress guard, room-slot policy, public failure/evidence shape, route/arrival ordering, process yield behavior, or the single retained EngineRuntime owner. No API, schema, ORM, product-behavior, Run/provider/model, or service transaction work is included.
