# Person-state history reducer projection JIT

## Goal and exact base

This child slice continues the people and API projection decomposition in [the repository source decomposition plan](repository-source-decomposition-plan.md). Its source base is the manager-owned integration head `b6774febb2557ec0f8b6c80a009f524aaf9f0e1f`, which includes the Run/person projection package split from PR #356. Refresh this JIT and source map whenever the assigned base changes. This JIT authorizes only a behavior-preserving extraction of the pure historical person-state reducer after fresh exact-plan review.

## Source map and boundary

`world/history_views.py::reduce_person_state_events(events)` is a pure reducer over already normalized `WorldEvent` inputs. It reads typed event names, event person/activity/location identity, payload fields, and input order. It does not query models, perform HTTP work, or mutate events. It returns the existing `(location, activity, error)` projection tuple and fails closed for invalid or incomplete history.

Move that function, unchanged in behavior, to `world/api/projections/person_state.py`. Import the reducer in `world/history_views.py` so the historical `world.history_views.reduce_person_state_events` symbol remains available to callers and tests. Keep `person_state_at`, `run_event_history`, `_query_integer`, `_event_payload`, page-size constants, request validation, querysets, authorization, event coverage/cursor checks, error/status mapping, and `JsonResponse` construction in `world/history_views.py`. Do not change `WorldEvent`, schema, API fields, event meaning, ordering, or history coverage.

The new module may depend on `world.codex` typed event enums and standard-library types only. It must not import Django models, `world.services`, views, or query helpers. Existing callers found at this base are `world.history_views.person_state_at` and tests importing from `world.history_views` in `world/test_engine.py` and `world/test_history_api.py`; preserve those imports. No separate legacy facade is needed.

## Accepted behavior contracts

- ADR-0048 is authoritative: current `Person` and `Activity` rows remain current-state authority; historical as-of state is derived only from typed source-linked events.
- Preserve stable event order and existing handling of duplicate/missing baselines, invalid departure/arrival, activity identity/status mismatches, pauses/resumes, terminal events, and unknown event kinds.
- Preserve independent location/activity states, including unknown location when an activity transition occurs while in transit.
- Never infer historical state from current rows, planned routes, destinations, schedules, options, actors, or mutable relationships.
- Keep history coverage and cursor validity checks in the transport/query layer; extraction must not imply broader coverage or completeness.
- Preserve response shapes, error codes, HTTP status, authorization, query ordering/limits, and compatibility imports.

## Validation and acceptance

Before source edits, run a fresh exact-base plan review covering the source map, import direction, compatibility and ADR-0048 boundary. For implementation, move only the reducer and the additive compatibility import. Compare the extracted function body/behavior against the reviewed source; do not rewrite its algorithm as part of extraction.

Run the existing focused behavior tests that exercise reducer and endpoint contracts:

- `world.test_history_api.PersonStateAtApiTests`, including paused activity behavior, same-time sequence ordering, typed-event filtering, wrong-destination fail-closed behavior, missing/legacy baseline behavior, cursor validation, and coverage handling.
- `world.test_engine.ReconstructedSimPyTests.test_split_route_leg_records_one_departure_and_projects_arrival`, which reaches the reducer using normalized engine departure/arrival events.
- Any additional directly affected test class discovered by the final import/use scan.

Acceptance requires all existing focused tests to pass, historical imports to resolve, and the exact diff to show that the endpoint/query/coverage code is unchanged. Do not add tests that only assert the new module or function name. If source review reveals the reducer is not behavior-pure or depends on a hidden transport/model contract, stop and revise the JIT before broadening the extraction.

## Explicit exclusions

No schema, model, event-writer, event-normalization, coverage, cursor, endpoint, response, or behavior changes. No refactor of `world.history_views` transport or queries. No Run/provider/model execution or shared runtime resource is required for this pure extraction.
