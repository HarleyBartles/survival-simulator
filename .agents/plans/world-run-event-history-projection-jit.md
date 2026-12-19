# Run event-history API projection JIT

## Goal and exact base

This is the next bounded read-side slice under the active people, knowledge, and API projections decomposition goal. Exact shared integration base: `26362fb54a097bfeba8a92b25b23eddf7464ebf9`. It includes the paginated person-history query/projection extraction, the Run lifecycle/RunUnitOfWork batch, Session 1's scenario/bootstrap/engine extraction batch, Session 2's reception queue extraction, and Session 3's advance preparation extraction. These integrations do not alter `world.api.projections.runs` event mapping or `world.history_views.run_event_history`; reception's `world/services.py` changes and the `world/runtime/advance.py` addition are outside this slice's two source files.

Move the run-wide event-history page query and event payload projection from `world.history_views` into `world.api.projections.runs`. Reuse the same event payload mapper from `serialize_run` so the run detail and paginated event-history APIs continue to emit identical event objects. Keep `history_views.run_event_history` as the GET-bound HTTP transport function.

## Source and caller map

At the exact base:

- `world/history_views.py::_event_payload` maps one `WorldEvent` into the public event shape: sequence, simulation time, clock label, kind, actors, optional location name, causal event sequence, causal decision ID, and payload. For `SEAT_QUEUE_JOINED`, it omits `people_ahead` from the public payload.
- `world/history_views.py::run_event_history` parses `limit` and `before_sequence`, maps malformed queries to HTTP 400, checks Run existence and maps absence to HTTP 404, selects the Run's events with location, applies an exclusive sequence cursor, fetches `limit + 1` rows in descending order, reverses the selected page into ascending response order, computes `has_older`/`next_before_sequence`, and wraps the output in `JsonResponse`.
- `world/api/projections/runs.py::serialize_run` has a second event-to-payload projection with the same field set and `people_ahead` redaction. It selects the latest 150 Run events descending and presents them ascending. Existing API behavior tests compare a paginated event-history record directly with the corresponding run-detail record.
- The URL name `run-event-history` continues to target `history_views.run_event_history`. The view and `_query_integer` are not moved. Existing tests reach the endpoint through Django's route rather than calling a projection helper directly; no direct caller or patch target of `_event_payload` or `run_event_history` was found outside the route/test surface.

## Bounded target and contracts

Add a private event mapper and a private page projection in `world.api.projections.runs`. Use the current `world.time_format.clock_label` dependency already imported by `runs.py`. Reuse the event mapper in `serialize_run` rather than retaining a parallel field/redaction mapping. Keep the Run existence check in the view so its 404 behavior and HTTP responsibility remain explicit; the projection helper accepts the validated Run ID, page limit and optional cursor, and returns the existing page dictionary.

Preserve all of the following:

- Request method, query allowlist behavior, repeated/non-integer/out-of-range query errors, defaults, limits, response status and error bodies.
- The Run existence query and 404 mapping before event-page projection.
- Run scoping, `select_related("location")`, exclusive `sequence__lt` cursor, descending selection, single `limit + 1` page query, and ascending response ordering. Keep the query free of a count or a wider materialization.
- Exact response keys and values: `events`, `has_older`, `next_before_sequence`, and `limit`.
- Exact per-event keys, clock formatting, nullable location, causal references, actors and public payload. Continue redacting only `people_ahead` for the seat-queue-joined event, without mutating persisted JSON or broadening disclosure.
- Run detail's latest-150 event selection/order and its existing projection output, now through the shared mapper.
- Existing `history_views.run_event_history` and URL symbol, and the person-state/person-history endpoints, their query/view ownership, status handling, and compatibility imports.

No migration, schema, URL, auth, event vocabulary, payload meaning, history coverage, Run lifecycle, transaction or behavior change is in scope. Do not move `person_state_at`, its event/coverage queries or fail-closed contract in this slice.

## Validation and review

Before source edits, independently review this exact-base map against current source, tests, ADR-0003, ADR-0023 where privacy applies, ADR-0048's bounded-history limits, the current API projection package map, and applicable v2 invariants. Confirm the old and new event projections are behaviorally equivalent and the shared mapper does not introduce an import cycle.

Run `world.test_history_api.RunEventHistoryApiTests` and the focused `serialize_run` API coverage in `world.test_api`. Existing cases must continue to prove latest-page order, exclusive cursors across pages, Run isolation, bounded SQL selection without a count query, identical event objects between run-detail and paginated history, seat-queue payload redaction, physical-candidate recipient privacy, invalid query errors, and missing-Run 404 behavior. Keep the existing meaningful behavior tests; do not add a test that only checks file placement or imports.

Acceptance: exact API/event JSON remains unchanged; event-history route and transport remain in `history_views`; both endpoints use one payload mapper; focused behavior tests, Ruff, relative-plan-link validation and `git diff --check` pass; fresh independent exact-head review is PASS. No live Run or provider/model call is needed. If the event projection needs to broaden/redesign public payload or private evidence semantics to share the helper, stop and revise the JIT instead.

## Exclusions

Do not move the as-of person-state query/coverage/cursor logic, URL routing, request parsing, `JsonResponse` or HTTP errors. Do not alter the separate person-history paging helper, causal event records, evidence links, physical exposure candidate records, database schema or serialized API contract. No generic history framework is authorized.
