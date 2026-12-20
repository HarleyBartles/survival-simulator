# As-of person-state API projection JIT

## Goal and exact base

This is the next bounded read-side slice under the active people, knowledge, and API projections decomposition goal. Exact shared integration base: `ca841868d5f93c3268e4d820c3baf401fd3538dc`. It includes the run-wide event-history projection in `world.api.projections.runs` (shared integration commit `f34e6bca`), Session 3's advance terminalization/snapshot persistence helpers in `world.runtime.advance_completion` and `world.runtime.advance_persistence`, and Session 2's reception wait/leave choice extraction in `world.reception.service_choices`. These intervening service/runtime changes do not modify `history_views.py`, `person_state.py`, `config/urls.py`, or `test_history_api.py`. At this exact base, the `person_state_at` query and response-data assembly still remain in `world.history_views`.

Move the as-of person-state coverage/cursor checks, typed-event query and response-data projection into a dedicated `world.api.projections.person_state_at` module. Keep the Django GET view, URL, query parsing, HTTP status/error mapping, and Run/person 404 lookup in `world.history_views`. Preserve the pure reducer in `world.api.projections.person_state`.

## Exact source and caller map

At the exact base:

- `config/urls.py` binds `person-state-at` to `history_views.person_state_at`; this route name/path remains unchanged.
- `world/history_views.py::person_state_at` validates required `at`, optional `through_sequence`, and the query-name allowlist; resolves Run and the Run-scoped Person; builds declared coverage; rejects unsupported/incomplete coverage and uncovered times as `known=false`; verifies a supplied cursor is an event in the same Run at the requested time; handles the cursor-beyond-coverage boundary; queries typed person events through the requested time and reduces them; and serializes the current response with `JsonResponse`.
- `world/api/projections/person_state.py::reduce_person_state_events` is a pure reducer over normalized `WorldEvent` rows. It uses typed initialization, movement and activity transitions, and returns unknown for unsupported, missing or contradictory history. Keep this module pure and unchanged in this slice.
- `world/test_history_api.py::PersonStateAtApiTests` exercises same-time sequence boundaries, typed-event-only projection, in-transit and terminal activity state, invalid arrival fail-closed behavior, legacy/missing baseline, invalid cross-time cursor and outside-coverage behavior. The existing tests in `world/test_engine.py` and `world/test_history_api.py` import the reducer through `world.history_views`; preserve that compatibility binding.
- `world/test_openapi_contract.py` and `world/test_reception_service.py` also call the named route. Keep them and the existing OpenAPI operation in the behavior surface; do not change API/schema.
- No other direct `person_state_at` caller or patch target was found beyond the URL binding and route-based tests.

## Bounded target and response ownership

Add a private helper in `world.api.projections.person_state_at`, accepting the already-resolved `run`, `person`, `at_time`, and optional `through_sequence`. It owns coverage assembly/checks, same-Run/same-time cursor-event lookup, coverage sequence clamping, the scoped typed-event query and the existing result dictionary. It calls the existing pure reducer. For an invalid supplied cursor, return a unique `None` sentinel; the view maps that result to the exact existing HTTP 400 body. For all valid requests, the helper returns the unchanged projection dictionary, including its existing `known`, `reason`, and `coverage` fields.

Keep `history_views.person_state_at` responsible for `@require_GET`, integer/query allowlist validation, Run and Person lookups (including `.only("id")`), 400/404 status and body mapping, and `JsonResponse`. Keep the reducer import in `history_views` as a compatibility export for current tests and callers. The new module must not depend on `history_views` or introduce an import cycle.

Preserve the current Run-scoped/person-scoped query, selected location relation, inclusive coverage/time bounds, `(simulation_time, sequence)` order, same-time sequence cutoff and all current response fields. Do not infer historical state from current `Person`/`Activity` rows, room assignment, schedule, target, route or decision packet. Do not read or expose private candidate/evidence/decision-prompt data. Unknown and fail-closed states remain first-class results. Do not bound or truncate the history event set as part of this move.

## Behavior and validation

Keep and run `PersonStateAtApiTests`, route coverage in `world.test_openapi_contract`, and the relevant route use in `world.test_reception_service`. Add behavior assertions only for real uncovered branches: (1) a valid event cursor at the declared end time but above `history_coverage_through_sequence` returns the existing unknown result with `cursor_beyond_declared_coverage`; and (2) missing Run and missing Run-scoped Person preserve the existing 404/error response. Prove each added assertion fails when its covered branch is deliberately broken, then restore the implementation. Do not add file-placement or import-string tests.

Acceptance: API route, response shape/status/error messages and source-event semantics remain unchanged; HTTP request parsing and 400/404/JsonResponse ownership remain in `history_views`; the reducer stays pure; coverage/query/result projection lives in the new API projection module; privacy, causal order and fail-closed behavior tests pass. Run focused Django validation, Ruff, links and `git diff --check`; obtain fresh exact-plan and exact-diff review before handoff. No migration, schema, URL, OpenAPI, source writer, Run lifecycle, transaction, runtime, provider or model behavior change is in scope.

## Exclusions

Do not edit history writers, Run coverage persistence, current state, migration/model contracts, event vocabulary, `person_history`, the run-wide event-history page, or the shared run/person serializers. Do not change the accepted bounded projection contract in ADR-0048 or broaden it into event sourcing or a generic history framework. If preserving the current as-of contract requires a new API, persisted field, event meaning or product decision, stop and report the exact gap.
