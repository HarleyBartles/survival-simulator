# Room-visit query composition domain JIT

## Authority and exact base

This is a behavior-preserving read-projection extraction within the active Session 4 People/history API decomposition goal. The exact base is current `main@24f22bd1ce7190bb258e6068c2951d96e681beec`, after PR #362 merged. The earlier room-visit projection JIT delivered the row payload helpers to `world/housekeeping/visit_projections.py`; this successor moves the remaining room-visit query and list composition into that same owner. It does not refresh or edit the manager-owned repository decomposition parent. The staff-work offer batch is an independent owner commit and is not in this base; its `world/people/projections.py` import hunk may need ordinary serial merge resolution if the manager admits both batches. Keep this change in the isolated owner branch and hand it to the manager for the rolling accumulation PR.

## Current source and behavior map

- `world/housekeeping/visit_projections.py` owns `_room_visit_latest_outcome`, `_room_visit_requester_payload`, and `_room_visit_occupant_payload`. The row payloads and the latest-outcome event query stay unchanged.
- `world/runs/projections.py::serialize_run` currently queries room-visit requests with status `PENDING` or `EXPIRED`, selects `requester`, `target`, and `causal_event`, orders by `requested_at, id`, and retains the last row per `requester_id`. It separately queries pending responses for the Run, selects the request, target and requester, orders by `request__requested_at, request_id`, and retains the last response per `person_id`. These maps are passed to `world/runs/people_projection.py::_run_person_projection`, which owns role-specific top-level Run person payload composition.
- `world/people/projections.py::serialize_person` currently selects up to eight sent requests and up to eight received responses. Sent requests are relation-loaded and ordered by descending `requested_at, id`; received responses load request, target and requester, and are ordered by descending `request__requested_at, id`. It builds requester and occupant row payloads, then sorts their combined `room_visits` list by ascending `(requested_at, id)`. The caller continues to own selected Person loading, knowledge, meals, reception and other person payload fields.
- `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_room_visit_projection_exposes_only_each_participants_own_response` covers the Run and People endpoint shapes, requester/occupant privacy and response isolation. `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests.test_all_room_occupants_allow_then_reconstructed_cleaning_completes_once` covers the latest persisted outcome projection. Session 1 has a separate test-organization slice for housekeeping behavior tests; this JIT does not edit test files or depend on a particular moved test-module path.
- ADR-0023 requires physically present occupants' answers to remain private and independent. No model, route, transaction or product contract changes are needed.

## Bounded change

- Add `room_visit_projections_for_run(run)` in `world/housekeeping/visit_projections.py` to own the two existing Run-scoped query/map loops. Return the request-by-requester and pending-response-by-occupant maps without changing their status filters, relation loads, order, last-row winner behavior or key type.
- Add `room_visit_history_for_person(person)` in the same module to own the two existing person-scoped queries, the eight-row limits, relation loads, row payload composition and final ascending combined sort. Keep the current independent requester and occupant payload shapes.
- Change the Run and Person projection call sites to delegate these responsibilities. Keep `_run_person_projection` arguments and response ownership unchanged. Do not move Run's selected people, locations, activities, boundaries, events or other projection queries.
- Preserve current `world.services` exports for the three row payload helpers. Do not add new compatibility exports: the new composition functions are internal domain interfaces used by the Run and People projection modules.
- Do not change the external routes, status/method handling, API response keys or values, recipient privacy, query cutoff, maximum rows, ordering, outcome lookup, models, schema, event writes, transactions or Run/Boundary lifecycle.

## Validation and review

- Obtain fresh independent exact-plan review against the exact base before source edits.
- Run the existing room-visit API test and latest-outcome behavior test named above; preserve their assertions. No new test is required unless the current source audit establishes an uncovered behavior contract. Do not add module-placement tests.
- Run `python manage.py check`, compileall for changed modules/tests, Ruff on changed Python files and `git diff --check`.
- Obtain a fresh independent exact-diff review of the final owner commit. Fix any finding, repeat affected checks and review the corrected diff.
- Hand off the exact owner commit, review result and local evidence for serial integration into the current manager-owned rolling accumulation. Do not create a per-batch PR or edit the manager branch.

## Stop boundary

Stop if current callers or tests show that a moved query depends on caller-owned transaction, lock, request validation or a response contract that cannot be preserved. Keep room-visit writes, choice processing, history event persistence, model/schema work and HTTP route ownership outside this slice. Report a concrete dependency rather than widening the projection boundary.
