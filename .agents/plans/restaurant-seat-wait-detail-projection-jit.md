# Restaurant seat-wait detail projection JIT

## Authority and exact base

This is the next bounded read-projection slice in Session 4's active People/history API decomposition goal. The owner branch is `codex/s4-restaurant-seat-wait-projection` at exact rolling integration base `95d441d3f8e4ca952ef70f350783bf1d02e2a908`, the current PR #361 head. Exact current main is `9ca062fbc5092b74cb126509557bb93deccf4618`. Relative to the previously reviewed PR #361 head `ad3d30ce1c55f3d4cea4ff925f98b042e0e253f0`, the intervening changes extract restaurant meal completion persistence into `world/restaurant/meal_service_completion.py` and update its source plan/parent map. They do not change the selected person-detail seat-wait projection, its callers, or its Run API test. The current source map was rechecked against 95d441d3. Refresh this plan/source map if PR #361 advances before the candidate is frozen.

## Source map and responsibility

`world/people/projections.py::serialize_person` composes the person-detail response. Its meal seat-wait block locates the person's newest `WAITING_RESOURCE` Activity with the seating wait reason, then finds the latest `SEAT_QUEUE_JOINED` event scoped to the person's code and that Activity id. It derives the deadline from `resource_requested_at` plus the person's patience policy, and projects activity id, observed people ahead, requested/deadline/remaining times, and source event sequence. The sole production caller is the People detail projection. No endpoint, service transaction, model, migration, or `world.services` compatibility export owns or consumes this projection.

The code is restaurant-domain behavior and belongs in a new `world/restaurant/projections.py` helper, `meal_seat_wait_for_person(run, person)`. Keep `serialize_person` responsible for the existing response key and composition. The helper uses existing restaurant-meal vocabulary and policy from `world.codex`, and existing Activity/WorldEvent persistence. It must preserve the current Activity selection, exact owner/event predicates, newest-event order, queue payload read, patience deadline calculation, remaining-time clamp and null cases.

The existing `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_meal_seat_observation_is_projected_only_for_its_owner` is a genuine cross-domain API contract: it checks the People detail projection, Run event redaction and owner-only visibility. Keep it under the Run API test owner. Extend its assertions to cover `deadline_at` and `remaining_seconds`, which the current test does not verify. No test move or separate test file is needed.

## Scope

- Extract only the inline meal seat-wait query and projection into `world/restaurant/projections.py`.
- Replace the inline block in `serialize_person` with `meal_seat_wait_for_person(run, person)` and remove codex imports used only by that block.
- Extend the existing cross-domain API test with expected deadline and remaining seconds. Use the existing `meal_seat_wait_seconds` policy as the expected wait duration.
- Preserve the `meal_seat_wait` payload shape and `None` result when there is no matching waiting Activity, no `resource_requested_at`, or no matching queue event.
- Do not change restaurant allocation, meal choices, event writing, time policy, ORM schema, API routing, response status, event payload, public event redaction, or Run transaction ownership. Add no compatibility facade or generic projection registry.

## Acceptance and validation

- Existing behavior test continues to prove only the owning person's detail exposes the observed seat queue, and the public Run event does not expose `people_ahead`.
- Added assertions prove the deadline is request time plus the owner's patience-derived duration and remaining time is clamped against current Run simulation time. The fixture places the deadline in the past, so removing the clamp yields a negative value and fails.
- Keep the existing service choice tests unchanged; this slice does not alter frozen decision packet construction or wait/leave choice validation.
- Run focused Run projection API and restaurant meal-wait tests. Run `manage.py check`, compileall, Ruff on changed files and `git diff --check`. Compare any Ruff finding on `world/people/projections.py` with exact-base output.
- Demonstrate the new deadline or remaining-time assertion fails after a temporary targeted mutation of the projection formula, then restore and rerun the focused test.
- Obtain fresh independent exact-plan review before source/test edits, then exact-diff review on the final frozen source candidate. Fix findings and revalidate/re-review before manager handoff.

## Boundaries and stop conditions

The source is a read-only projection. Stop and refresh the plan if extraction requires changes to restaurant queue allocation, patience policy, event meaning, owner privacy, response shape, database transaction boundaries, schema or API routes. Do not edit the manager-owned common parent or rolling PR branch. Hand the reviewed owner commit to the manager for sequential integration; do not create a separate per-batch PR.
