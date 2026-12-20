# Person meal-history projection JIT

## Authority and exact base

This is the next bounded People/history read-side batch in the active Session 4 decomposition goal. It builds on owner commit `1a134e900eabe80232dfad071c56f1a928acfd28`, which contains the reviewed restaurant seat-wait projection and is based on PR #361's former head `95d441d3f8e4ca952ef70f350783bf1d02e2a908`. PR #361 has since merged to exact current main `55b8645a014811a9a1be46b76c33f938f7ee53e7`; `git diff 95d441d3 55b8645a` confirms the merge tree adds no source delta over that former head. The owner branch remains `codex/s4-restaurant-seat-wait-projection`; the seat-wait commit is a separate pending batch for the manager's next accumulation target. The selected MealRequest source and test map is unchanged by the main merge, but refresh if the manager's new accumulation head or owner source changes those paths. Do not edit the manager-owned branch.

## Source and behavior map

`world/people/projections.py::serialize_person` currently queries `person.meal_requests`, selects related `activity`, `service_location` and `causal_event`, orders newest sequence first, takes 12 rows, reverses them to chronological order, and serializes each with `_person_meal_history_payload`. The payload helper already lives in `world/history/person_payloads.py`; the person detail response places the result under the existing `meal_history` key. The sole production call site is the People detail serializer. `world.services` re-exports `_person_meal_history_payload` as a historical compatibility name; preserve that name and binding.

The query and payload are a person-history read projection. Move their composition to `world/history/person_history.py::person_meal_history_projection(person)`, adjacent to `_person_detail_history_projection` and `_person_history_page`. Keep `serialize_person` as the response composer and assign the helper result to the same `meal_history` key. The helper should reuse `_person_meal_history_payload` and preserve the exact related-object loading, `-sequence` order, 12-row bound, and chronological reversal.

The existing cross-domain contract is `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_run_and_person_meal_projections_show_seats_orders_and_private_history`. It verifies the full meal-history item shape and that another guest has an empty list. Add a behavior-level cap/order assertion using 13 source records with distinct activities, events and MealRequest sequences; the owner detail must contain the newest 12 in increasing sequence order and must omit the oldest. Keep the test under Run API coverage because it verifies the HTTP payload alongside Run detail.

## Scope

- Add `person_meal_history_projection(person)` to `world/history/person_history.py`.
- Move only the current MealRequest query, related loading, newest-12 selection, reverse and payload mapping out of `serialize_person`.
- Keep the existing response shape, payload formatter, compatibility exports, route, ownership/privacy behavior, Run query semantics and transaction boundaries unchanged.
- Extend the existing Run API test with realistic 13-row MealRequest evidence and assert the exact 12 returned request times/order.
- Do not change MealRequest semantics, persistence, status handling, API routes, payload fields, Run event projection, model/schema, or staff/reception/restaurant behavior. Do not alter the manager-owned common parent or rolling PR branch.

## Validation and review

- Obtain fresh independent exact-plan review before source/test edits.
- Run the focused Run projection API test class after the move, plus `manage.py check`, compileall, Ruff on changed files and `git diff --check`.
- Demonstrate the new cap/order test fails after removing the 12-row limit, restore the query and rerun the focused test.
- Obtain fresh exact-diff review on the frozen owner commit; fix findings, rerun affected validation and repeat review before manager handoff.
- Hand off the exact owner commit for serial integration into PR #361. Do not create a per-batch PR.

## Boundaries

Stop and refresh the JIT if current source or the rolling head changes the MealRequest uniqueness/ordering, the person-history payload contract, the compatibility binding, or the API privacy boundary. This is a read-only package move and behavior test, not a persistence or product-behavior change.
