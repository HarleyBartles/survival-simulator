# Run-list summary projection JIT

## Scope and exact base

This is a behavior-preserving read-side extraction from the manager-owned `codex/repo-decomposition-integration` branch. The audited base is `421ead8b3b1881f75495ef906b4c3c044c85c468`, which contains the preceding as-of person-state projection extraction. Refresh this plan and its source/test map whenever the integration head changes before implementation or final review.

Move only the GET `/api/runs/` summary query and row-to-payload assembly from `world.views.run_list` into a focused helper in `world/api/projections/runs.py`. Keep `world.views.run_list` as the route-bound Django transport: preserve `@csrf_exempt`, `@require_http_methods(["GET", "POST"])`, GET response envelope, and all POST request parsing, validation, creation, error mapping, and response behavior. Do not change the route, OpenAPI schema, models, or API payload.

## Exact source and caller map

- `config/urls.py` binds the named `run-list` route `/api/runs/` to `world.views.run_list`.
- At the audited base, `world.views.run_list` has an inline GET branch that selects `Run.objects.order_by("-id")[:50]` and constructs each summary row. It projects `id`, `scenario`, `status`, `simulation_time`, formatted `clock`, `provider`, `seed`, meal capacity/duration, guest cleaning duration, schedule, observation end, staff-room offer response duration/count/time-sharing, and restaurant table capacities.
- Restaurant table capacities are selected per Run with `item.restaurant_tables.order_by("code").values_list("seat_capacity", flat=True)`. Preserve this explicit code ordering even though `RestaurantTable.Meta.ordering` sorts by seat capacity then code.
- `world.api.projections.runs` already owns run-wide response projections and imports `clock_label` directly from `world.time_format`; the new helper belongs here and may own the Run query plus its payload mapping. Avoid routing through `world.services` for formatting or query reuse.
- `world.views` continues to import `Run` for other endpoints. `clock_label` is only used by this GET summary branch in `views.py` at the audited base; remove that import there when the branch is moved. Existing imports from `world.services` and the named URL remain unchanged.
- Existing response-contract coverage is in `world/test_openapi_contract.py::OpenApiResponseContractTests.test_created_run_list_detail_event_and_person_responses_match_the_schema`, which checks the GET response and `guest_room_cleaning_seconds`. Existing `world/test_api.py::HotelRunApiTests.test_time_sharing_opt_in_is_snapshotted_and_visible_only_when_requested` checks the opt-in field in list output. These do not prove the 50-row cap, newest-first order, or table-code ordering.

## Behavior and boundaries

Preserve the exact 50-row newest-first selection, field names and values, JSON envelope, clock formatting, and table capacities in ascending table-code order. Keep query semantics and ORM access within the projection helper; retain URL dispatch and HTTP response construction in the view. Keep the route's POST branch byte-for-byte behavior-equivalent and retain existing API/OpenAPI response contracts. Do not add a generic serializer/query framework, modify `serialize_run`, change list fields, expose additional model data, or move unrelated routes.

## Validation plan

1. Add a behavior test through the named GET route using direct persisted Run and RestaurantTable fixtures only (no run creation service, simulation advancement, provider, or runtime). Create 51 Runs with distinguishable IDs and two tables whose capacity order differs from their code order. Assert exactly 50 rows are returned, ordered by descending Run ID, the oldest row is excluded, every summary value/field is correct for representative non-default Run settings, and capacities follow table code rather than model default capacity ordering.
2. Demonstrate the test can fail for the behavior it protects before restoring the code: mutate the row cap/order and table ordering independently and confirm the corresponding assertions fail. Avoid a change-detector assertion about which helper/module handled the request.
3. Run the focused API test(s), relevant OpenAPI response-contract test, and Ruff for changed Python. Run the repository's required local gate for the final exact source diff, then get fresh independent exact-diff review and validate the diff/link surface.
4. Hand off the reviewed commit to the manager for integration into PR #356. Do not create a separate PR to main. Refresh the parent/JIT and revalidate if the integration branch advances before handoff.

## Stop conditions

Stop and report the exact contract gap if preserving this extraction requires changing route methods, response fields, ordering/cap, authorization, schema, or POST behavior. No runtime, database helper, live Run, provider/model, or shared resource is needed for this slice.
