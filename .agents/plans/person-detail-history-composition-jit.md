# Person-detail history composition JIT

## Authority and exact source

This JIT is refreshed at owner branch HEAD `03f876e8ba5cf2ea687b63e2b0396bc9ca74d3cc`, after the reviewed scenario-manifest module move. The owner branch `codex/s4-scenario-run-summary-projection` is based on exact `origin/main@24f22bd1ce7190bb258e6068c2951d96e681beec`; the manager owns the common plan and rolling integration.

## Source map and concern boundary

`world.people.projections.serialize_person(run, code, bounded_history=...)` remains the person-detail API payload owner and selects the Person/owner-specific staff context. At lines near 90-110 it also composes the detail's history fields inline from existing domain read helpers: meal history, meal seat-wait, reception service history, each participant's private room-visit history, and the existing bounded/unbounded activity/event/decision history projection. This makes the person detail aggregator import five history/projection concerns directly.

Create `world/people/history_projections.py` with a `person_detail_history_fields(run, person, *, bounded_history=False)` function. Move only the current composition and room-visit query/merge/sort block into it. Keep each existing underlying source function in its owning domain: `world.history.person_history`, `world.restaurant.projections`, `world.reception.projections`, and `world.housekeeping.visit_projections`. Keep `world.people.projections.serialize_person`, its signature, person lookup/query, staff offers/tasks, knowledge/evidence projection, base response keys, and return shape in place; it calls the new helper and merges the same fields. There are no tests patching the moved private helpers through `world.people.projections`, and the old public `serialize_person` import binding remains.

## Behavior and privacy invariants

- Preserve all existing person-detail history keys and values, ordering, limits and bounded-history default/opt-in behavior.
- Preserve latest-window queries and their exact query ordering for room visits; combine sent requests and received responses and sort by `(requested_at, id)` exactly as today.
- Keep each room-visit requester response private to that requester and each occupant response private to that occupant. Meal, seat-wait, reception and evidence/history projections stay scoped to the current Person/Run/as-of context as they are today.
- Add no query beyond the moved existing ORM calls, no new domain semantics, route/payload changes, schema or persistence changes.

## Validation and review

Run the existing relevant behavior tests: `world.runs.tests.test_run_projection_api.HotelRunApiTests.test_reception_history_returns_newest_twelve_in_chronological_order`, `...test_run_and_person_meal_projections_show_seats_orders_and_private_history`, `...test_person_meal_history_is_newest_twelve_in_sequence_order`, `...test_room_visit_projection_exposes_only_each_participants_own_response`, and `world.history.tests.test_person_history_api.PersonHistoryApiTests.test_bounded_person_detail_keeps_only_latest_window_and_default_remains_full`. Also run `world.people.tests.test_person_detail.PersonDetailApiTests`. These prove the composed fields, privacy, latest limits and bounded/unbounded contract without a change-detector test. Run `manage.py check`, compileall on changed modules, Ruff on changed modules (account for the six pre-existing F401s in `world/scenario.py` only if it remains in the diff), and `git diff --check`. Obtain fresh exact-plan review before source edits and fresh exact-diff review on the final commit.

## Delivery and stop conditions

Commit the JIT and implementation on the isolated owner branch for manager-owned rolling integration. Do not edit the manager branch or create a per-batch PR. Preserve query execution and participant privacy. Stop if composition requires a new ownership rule, query window, schema/API change or history interpretation decision. Keep the broad People/history decomposition goal active.
