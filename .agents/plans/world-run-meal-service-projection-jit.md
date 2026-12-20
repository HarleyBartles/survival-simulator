# Run meal-service API projection JIT

## Scope and exact base

This is a behavior-preserving read-side extraction on manager-owned PR #356. The exact source base is `1b8d295d6c4dbb5b9d3ea7d87bfc26f245b0eac5`; refresh the source map and parent plan if the shared integration head changes before final validation. The pending-decision projection is already integrated in this base. Since the prior 1bc49ce7 candidate, Session 3 extracted the notice-observation writer to `world/notice_observations.py` and changed its `world.services` adapter/callers. That incoming delta does not touch `world/api/projections/runs.py`, the meal-service response, or `world/test_services.py`; retain those exact meal-projection hunks and do not touch the notice writer/adapter.

Move only the `meal_service` response projection from `world/api/projections/runs.py` to `world/api/projections/meal_service.py`. Keep `serialize_run` responsible for loading locations, deriving their shared occupant counts for both map markers and meal seats, loading the rest of the Run detail, and assembling the top-level response. The new helper may own the existing meal request/preparation count queries, seat-use count query, active-preparation query and response mapping as one cohesive meal-service read boundary.

Do not include the adjacent `reception_service` summary, person payloads, kitchen simulation operations, schedule policy, meal mechanics, or any write/runtime path. No API schema/field changes, provider/model calls, Run execution, dependency changes or ADR change are in scope. This refactor does not amend the accepted meal-service behavior in ADR-0029, ADR-0031, ADR-0034, ADR-0052 or ADR-0056.

## Source and caller map

At exact base `1b8d295d`:

- `world/api/projections/runs.py::serialize_run` loads `locations` once in floor/y/x order and computes `occupants_by_location` from the already selected Run people. Both values also feed the location marker projection and must remain owned by `serialize_run`.
- The meal order count query groups `run.meal_requests` by status. The unresolved order total counts only PENDING, PREPARING and READY. Preserve every serialized status key from `MealRequestStatusName`, including zero values.
- The seat-use query groups active orders (PENDING, PREPARING, READY) by service-location primary key. The response lists only locations with the `eat` activity and includes location code/name, current occupants, order seats in use, and the location's eat capacity. Use the existing location list and occupant map; do not add a query or infer capacity from orders.
- The active-preparation query selects only PREPARING and PAUSED rows, selects request service location, task, assigned slot cook and currently occupied slot cook, and orders by preparation sequence. Preserve the distinction between historical `slot` and current `occupied_slot`: cook name/code and slot number are nullable when no slot currently points to the preparation.
- Preparation counts group all preparation rows by status and emit every `MealPreparationStatusName` key, including zero values. Keep the active-preparation payload fields and order unchanged.
- The separate reception count query and `reception_service` response remain in `serialize_run`. This JIT must not combine those concerns even though both are adjacent in the same serializer.
- `world/test_api.py::HotelRunApiTests.test_run_and_person_meal_projections_show_seats_orders_and_private_history` exercises the run-detail `meal_service` order count and restaurant seat occupancy/capacity/occupants alongside owner-scoped person meal history.
- `world/test_services.py::StaffWorkOpportunityTests.test_released_running_meal_keeps_deadline_and_reports_live_owner_during_takeover` exercises `serialize_run` active preparation payloads before and after current cook/slot ownership changes. Preserve the response's current-owner semantics and historical due time.
- Other run-detail consumers read `meal_service` from `serialize_run`; preserve the key and nested response shape for the existing HTTP/OpenAPI contract tests.

## Extraction boundary and invariants

Add a single `_meal_service_projection(*, run, locations, occupants_by_location)` function returning the current `meal_service` dictionary. Call it from `serialize_run` at the current query order position, before the separate reception count query, and assign its return value directly to the existing top-level `meal_service` key. Remove only the meal-specific local query/mapping statements and imports no longer needed by `runs.py`.

Preserve the order and filters of all four existing ORM queries, the existing selected relations, every count key/default, the exact unresolved-order statuses, seat inclusion/capacity/occupancy meanings, preparation ordering, nullable current-cook/slot projection, and every nested response field. The helper remains read-only and does not own a transaction, mutate Run state, call the engine, or introduce a second data source. Do not touch reception summary assembly or other serializer/query order beyond relocating these existing statements as a contiguous meal-service concern.

## Validation and review

1. On the refreshed exact base, capture the focused API and service behavior baseline before editing. After extraction, rerun `HotelRunApiTests.test_run_and_person_meal_projections_show_seats_orders_and_private_history`, `StaffWorkOpportunityTests.test_released_running_meal_keeps_deadline_and_reports_live_owner_during_takeover`, and the applicable run-detail/OpenAPI response contract test.
2. Inspect whether existing behavior coverage reaches the preparation status counts, zero-valued status keys, paused preparations, and no-current-slot case. Add a focused behavior assertion only for a real uncovered response contract; do not add module-shape/change-detector tests.
3. Prove a new assertion can fail if one covered meal projection behavior is broken, then restore the implementation. Do not commit mutation receipts.
4. Run Ruff on changed production files, `py_compile` where useful, and `git diff --check`. Obtain a fresh independent exact-diff review on the frozen final candidate and send the owner commit/evidence for sequential manager integration into PR #356. Do not create a separate PR to `main`.

## Stop conditions

Stop and report a precise contract gap if preserving the read projection requires changing meal demand, seat allocation, preparation timer/ownership, response privacy, persisted state, API schema, or reception behavior. Preserve all accepted ADR semantics; do not reinterpret `world/test_services.py` mechanics assertions as authorization to change simulation behavior.
