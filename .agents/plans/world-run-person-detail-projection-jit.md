# Run-detail person projection JIT

## Scope and exact base

This is the next behavior-preserving read-side slice on manager-owned PR #356. The exact shared base is `bc41ed86151dd3eb7f476be0cdfaf0b2f579eaae`. The Run meal-service projection is integrated at this head in `world/api/projections/meal_service.py`; combined hosted run `50566682126` has Frontend green and Django in progress. Session 2's staff-task choice extraction is also present in this base and does not touch the API projection files selected here.

Extract the per-person row mapping currently inline in `world/api/projections/runs.py::serialize_run` into a cohesive helper in `world/api/projections/run_people.py`. The helper accepts the already-loaded Person, Run and pre-resolved row inputs from `serialize_run`; it must add no queryset, write, mutation or transaction/runtime behavior. Keep query construction, selected relations, ordering, row selection, aggregate summaries, top-level Run response assembly and transport in their current owners.

Do not alter `serialize_person` or person-history projections, the meal/reception summaries, query count/order, response keys/values, staff task visibility, room-visit privacy, schedule behavior, simulation state, schema or OpenAPI. No runtime Run, provider/model, dependency, ADR or migration changes are in scope. The parent decomposition plan and this JIT are live planning artifacts; preserve both through PR #356 completion.

## Source and caller map

At exact base `bc41ed86`:

- `world/api/projections/runs.py::serialize_run` owns the Run-detail query and assembly. It loads Run people ordered by primary key with `location` and `supervisor`, and prefetches only `OPEN_ACTIVITY_STATUSES` as `open_activities`, selecting each activity's `origin` and `target`. Keep this queryset and its relation behavior unchanged. The current mapper conditionally dereferences `activity.staff_task.code` when `staff_task_id` is set; preserve that existing lazy relation access and its condition without adding `select_related`/prefetch or moving query construction.
- `serialize_run` also owns the existing Run-wide staff-task query and creates `owned_tasks`, `offers_by_recipient`, `room_visits_by_requester`, and `room_responses_by_occupant`. Keep their filters, ordering, relations, precedence and owner scope in `runs.py`; pass each person's resolved row inputs into the new helper without another query.
- The current inline person mapping returns identity/name/role, staff profile, party and physical traits, staff schedule, location, needs, intention and label, owner task, offers, one participant-scoped room-visit view and current activity. Move this mapping as a single responsibility. Do not merge it with the independent Run-wide `staff_tasks`, map, connections, events, reception or meal-service projections.
- Existing profile and schedule helpers are imported from `world.service_domains.staff_profile_projections`; room-visit requester/occupant helpers come from `world.service_domains.room_visit_projections`; staff-task/offer payload helpers come from `world.staff_work_payloads`. Reuse these existing helper contracts from the new module rather than duplicate or revise them.
- Activity projection uses the first prefetched open activity or `None`; it emits the current fields and only derives `current_leg` when stage is TRAVEL and `route_index` is within the saved route. Preserve saved route, origin/target, status/stage/wait reason, service window, timestamps, task code and remaining time. Do not advance or recompute the route or activity.
- Room-visit precedence is occupant response first, otherwise requester view, otherwise `None`. Existing helper payloads intentionally avoid exposing other participants' private responses. Preserve the exact per-person map lookup and null behavior.
- Existing behavior coverage in `world/test_api.py` includes `HotelRunApiTests.test_run_detail_exposes_the_saved_travel_route_without_moving_the_person`, `HotelRunApiTests.test_room_visit_projection_exposes_only_each_participants_own_response`, `HotelRunApiTests.test_run_projection_shows_work_schedule_and_only_owners_task_in_person_detail`, `HotelRunApiTests.test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet`, and `HotelRunApiTests.test_run_and_person_meal_projections_show_seats_orders_and_private_history`. Keep these tests in their present test owner and move no test classes.
- `world/test_openapi_contract.py::OpenApiResponseContractTests.test_created_run_list_detail_event_and_person_responses_match_the_schema` guards the unchanged public response shape. Current consumers enter through `world.views` and `serialize_run`; neither transport nor the API contract changes.

## Extraction boundary and invariants

Add one private `_run_person_projection(...)` helper in `world/api/projections/run_people.py`, with an explicit keyword-only signature for the Run, Person, resolved owned task, recipient's already-projected offers, room-visit response and room-visit request. Have `serialize_run` retain its current lookup logic and call the helper in the existing `people` list comprehension in the same order. The helper may call the existing staff-profile/schedule, room-visit and staff-task payload helpers and read the first `person.open_activities` row. It must add no ORM query; preserve the current conditional lazy `activity.staff_task` dereference exactly, without broadening it or changing relation loading.

Preserve exact response shape and values, role-specific staff profile visibility, schedule input from the current Run including break overrides, private task ownership, offer ordering, requester-versus-occupant room-visit precedence, activity selection and saved travel route behavior. Preserve `serialize_run` query ordering/count and top-level response mapping. Keep imports one-directional so `runs.py` may import the new helper and `run_people.py` does not import `runs.py`. No compatibility export is required for this new private helper unless the exact current consumer scan finds a real import/patch target.

## Validation and review

1. Before extraction, run the focused existing run-detail person behavior tests listed above and the exact OpenAPI response contract test on base `bc41ed86`.
2. After extraction, rerun those focused tests. Confirm response objects are equivalent for covered identity, schedule, task ownership, room-visit privacy, route/current-leg and no-open-activity cases. Do not assert module shape or exact helper call counts.
3. Use a targeted mutation of one real projected field covered by these tests (for example, remove the saved `current_leg` projection) to prove the behavior assertion fails; restore the source and rerun the focused tests. Do not commit mutation receipts.
4. Run Ruff on changed production files, `py_compile` where useful, and `git diff --check`. Obtain fresh independent exact-plan and exact-diff review within the same active broad goal, then hand off the reviewed owner commit for sequential integration into PR #356. Do not create a separate PR to `main`.

## Stop conditions

Stop and report if the extraction reveals that preserving behavior requires changing staff/guest privacy, owner task visibility, room-visit semantics, schedule meaning, route/state behavior, API schema, ORM query ownership or transaction/runtime contracts. Do not fold in query optimization, response redesign, or another service concern.
