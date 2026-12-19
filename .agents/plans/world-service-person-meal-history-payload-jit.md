# Person meal-history payload extraction JIT

## Status and exact base

- Status: refreshed implementation JIT for exact shared integration base `13e71a00109deda6fbd36b18b9588d66d90c16ef`; the selected serializer query and meal mapper are unchanged by the integrated `_apply_boundary` Activity-history extraction and engine schedule-policy extraction. The current-base implementation scope and source map are active; verify each later code/document change against the reviewed contract.
- Target: manager-owned integration branch `codex/repo-decomposition-integration`.
- Audit base: `13e71a00109deda6fbd36b18b9588d66d90c16ef`.
- This is a behavior-preserving extraction of one person-detail API row mapper. It does not change simulation behavior, persisted meal state, public JSON fields, frontend types, queries, ordering, transactions, or ownership.

## Selected boundary

Move only the inline meal-request history row mapping in `serialize_person` from `world/services.py` into the existing `world/person_history_payloads.py` module as the pure helper `_person_meal_history_payload(item)`.

The mapping currently returns these fields from a selected `MealRequest` row:

- `status`
- `service_window`
- `service_location` (the related location name)
- `requested_at`
- `ready_at`
- `served_at`
- `activity_status`
- `causal_event_sequence`
- `causal_decision_id`

Keep query construction, owner scope, related-object loading, truncation and ordering in `serialize_person`. In particular, preserve the current person-owned `meal_requests` query with `activity`, `service_location` and `causal_event` selected, descending sequence order, limit of 12, and reverse to chronological output order. Keep the serializer's current call site and response key `meal_history`. Import the new helper alongside the existing `world.person_history_payloads` helpers; this is a new private binding used by the service call, not preservation of a previously existing name. Do not move or rewrite the other helpers. The module must remain one-way and must not import `world.services`, API views, the engine, RunRuntime, or providers.

## Source, caller and test map

At exact integration base `13e71a00109deda6fbd36b18b9588d66d90c16ef`:

- `world/services.py::serialize_person` starts at line 8584. It obtains the person from the requested Run before any detail projection.
- The request-row query is at lines 8621-8624; the inline nine-field projection is at lines 8625-8631.
- `world/person_history_payloads.py` owns decision, activity and event history payload mapping. Its compatibility import block in `world.services` occupies lines 8737-8744.
- `world/views.py` calls `serialize_person` from the person-detail endpoint at line 403. The HTTP route and response wrapper remain unchanged.
- `world/test_api.py::HotelRunApiTests.test_run_and_person_meal_projections_show_seats_orders_and_private_history` creates an owner meal request and checks the person's complete history row, while the other guest's history remains empty.

The existing test is the behavior gate. Strengthen its expected API row to cover the complete nine-field payload using the persisted fixture values, including null `ready_at`, `served_at` and `causal_decision_id`. Keep its separate other-person empty-history assertion. This is response-contract coverage, not a module-shape test. A mutation that omits or changes a mapped field must fail the endpoint assertion.

## Contracts and exclusions

- Preserve the per-person query scope and existing chronological response order; do not fetch or reveal another person's meal requests.
- Preserve the request's linked activity status and causal event/decision identifiers exactly as persisted. Do not reconstruct causal values or derive a new meal outcome.
- Keep meal request history detached/read-only. Do not create writes, transactions, locks, migrations, schema changes, API routes, or state changes.
- Do not touch meal-seat waiting, Run-level meal-service summaries, meal preparation, reception history, `serialize_run`, or the historical serializers' query boundaries.
- Do not change frontend types or validators. The existing API row contract is unchanged.
- Applicable accepted architecture includes ADR-0013 (detached API projections of Run state), ADR-0029 (durable owner-scoped meal requests and causal state), ADR-0031 (separate post-opening seat wait), ADR-0034 (per-order preparation lifecycle), and ADR-0052 (pre-service wait remains separate from orders). This structural move introduces no architecture decision or feature-map disposition change.

## Validation and acceptance

1. The helper maps exactly the existing nine keys and values; the existing service call uses it through `world.services` without moving query ownership.
2. The API test asserts the complete row, including causal event linkage and null lifecycle timestamps, and preserves other-person privacy.
3. Run the focused API behavior test, prove a mapped-field mutation fails it, restore the implementation, and rerun the focused test.
4. Run Ruff on changed Python files and `git diff --check`; inspect import direction and exact diff. Use the repository's applicable hosted integration checks for the final shared branch.
5. Fresh exact-plan review must pass before any source/test edit. Fresh exact-diff review follows implementation. Hand the reviewed commit to the manager for integration on the shared branch; do not create a separate PR to main.

## Stop conditions

Stop and return to the manager if the move requires changing the JSON shape, owner scope, query/relation loading, limit, ordering, stored meal lifecycle, causal links, transaction/lock behavior, frontend validation, schema, or another owner's source/test hunk. If a current exact-base map reveals that the existing test cannot falsify a missing row-mapping behavior, design a concrete endpoint-level assertion before source edits; do not add import or file-layout tests.
