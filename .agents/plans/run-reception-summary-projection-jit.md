# Run reception-summary projection JIT

## Authority and exact base

This is the next bounded read-projection batch in the active Session 4 People/history/API decomposition goal. It is planned against exact current `main@55b8645a014811a9a1be46b76c33f938f7ee53e7`; the owner's preceding meal-history batch is committed on `codex/s4-restaurant-seat-wait-projection` at `d7e234956365392ddbc33ca65160eca838ca30e0`. The completed reception seat-wait batch is already carried into the manager's rolling accumulation candidate. Do not edit the manager-owned branch or common decomposition parent/knot map.

## Source and behavior map

`world/runs/projections.py::serialize_run` currently groups `run.reception_service_requests` by persisted status, then builds the `reception_service` object from Run-owned capacity and service-duration settings plus per-status counts and the queued/in-service aliases. This is a domain read projection currently composed inside the Run response serializer. `world/reception/projections.py` already owns `reception_service_history_for_person(run, person)`, so the Run-wide read belongs beside the requester-scoped reception projection. `world.runs.projections` must retain its outer Run response composition and call a reception-domain helper, leaving the JSON object unchanged.

The existing behavior fixture is `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_reception_projection_shows_capacity_and_delivered_answer_only_to_requester`. It creates requests in all five persisted statuses and already checks the per-person privacy boundary. Extend its Run detail assertions to cover the full `requests` status mapping, the `queued` and `in_service` aliases, capacity and service duration. This exercises the actual Run detail endpoint while preserving the owner-only history assertions.

## Bounded change

- Add a Run-wide `reception_service_projection(run)` helper to `world/reception/projections.py`.
- Move the existing status aggregation and response object construction without changing query shape, enum coverage, configured values, output keys or values.
- Replace the inline block in `serialize_run` with the helper call and remove imports used only by the moved projection.
- Strengthen the existing endpoint behavior test with the exact counts for all statuses and both aliases.
- Keep `world/runs.projections.serialize_run` responsible for composing the overall Run payload. Do not move routes, change API shape, alter reception persistence or policy, change history privacy, edit compatibility facades, or modify transactions/query scope beyond relocating the existing projection.

## Validation and review

- Obtain fresh independent exact-plan review before source/test edits.
- Run the focused `HotelRunApiTests` class, Django `manage.py check`, compileall, Ruff on changed Python files and `git diff --check`.
- Demonstrate that the new behavior assertion fails if status aggregation is replaced with an empty mapping, restore the implementation and rerun the focused class.
- Obtain a fresh independent exact-diff review of the final owner commit; fix findings and repeat affected validation/review as needed.
- Hand off the exact reviewed owner commit to the manager for serial admission into the rolling accumulation PR. Do not create a per-batch PR or edit the manager-owned branch.

## Boundaries

This is a behavior-preserving ownership move. Stop and refresh the JIT if current main changes the Run detail contract, ReceptionServiceRequest status vocabulary, or query semantics. No model, migration, URL, provider, Run lifecycle or simulation behavior changes are in scope.
