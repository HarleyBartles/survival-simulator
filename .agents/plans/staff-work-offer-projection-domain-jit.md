# Staff-work offer projection domain JIT

## Authority and exact base

This is a bounded People/Run read-projection batch in the active Session 4 decomposition goal. Target exact current `main@55b8645a014811a9a1be46b76c33f938f7ee53e7`; the isolated owner branch includes the already reviewed meal-history and Run reception projection batches through `2c530e9e84bfbb724e9e05d5c735b5300a5e9828`, which the manager has admitted to PR #362. The exact accumulated PR head is not required for this independent source boundary. Do not edit the manager-owned branch or shared parent/knot map.

## Source and behavior map

`world/staff_work/projections.py` already owns `_staff_task_payload` and `_staff_work_offer_payload`, but recipient filtering and list composition remain split across two API owners:

- `world/people/projections.py::serialize_person` queries the selected person's unexpired `StaffTask.Status.OFFERED` rows ordered by `offer_expires_at, code`, then appends unexpired pending `StaffWorkOffer` category offers ordered by `expires_at, code`.
- `world/runs/projections.py::serialize_run` builds `offers_by_recipient` from its already-loaded `staff_tasks` rows in their existing `available_at, code` order, then appends pending nonexpired `StaffWorkOffer` rows ordered by `expires_at, code`. Preserve its existing task-offer expiry behavior; it differs from person detail.

The existing endpoint coverage is in `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_staff_offer_projection_is_visible_to_operators_and_only_its_recipient` and `test_category_staff_work_offer_projection_preserves_payload_and_recipient_scope`. They exercise Run and People detail responses, recipient privacy, payload shape, and category-offer candidates. The current fixtures do not prove the distinct expiry behavior for a persisted task offer: Run detail projects the already-loaded offered task even when its offer time is expired, while person detail hides that task. Extend the first endpoint test with an expired `offer_expires_at`; assert it remains in the Run detail recipient projection and is absent from person detail. In the category-offer test, transition the same pending offer to a valid expired state (`created_at < expires_at < run.simulation_time`) and assert both Run and person detail omit it. These checks protect both existing path differences from accidental normalization during extraction.

## Bounded change

- Add domain-owned composition helpers to `world/staff_work/projections.py` for the Run-wide recipient map and selected-person received offers.
- Keep the Run-wide helper based on the caller's already-loaded offered `StaffTask` rows; it must not issue a duplicate query for those rows.
- Preserve the person-detail and Run-detail filters and ordering independently, including the different task-offer expiration behavior.
- Keep `_staff_task_payload` and `_staff_work_offer_payload` behavior unchanged; move only the offer query/list composition to the staff-work domain.
- Change only the two projection callsites and imports. Preserve their response keys, payload ordering, all relation loading, recipient privacy, Run/task query scope, transaction ownership, and the existing `world.services` compatibility names.
- Do not change offer persistence, lifecycle, expiry policy, decision ownership, URLs, models, API shape, event/evidence behavior or transaction boundaries.

## Validation and review

- Obtain fresh independent exact-plan review before source/test edits.
- Run the focused `HotelRunApiTests` class (including the two existing offer projection cases), Django `manage.py check`, compileall, Ruff on changed Python files and `git diff --check`.
- Demonstrate that the current recipient-privacy behavior test fails if the Run recipient mapping returns an offer to every person, and that the expired category offer appears if the `expires_at` filter is removed. The expired task assertion must fail if the extracted helper applies the person-detail expiry filter to Run detail. Restore each implementation and rerun the focused class. Do not add a module-placement test.
- Obtain fresh independent exact-diff review of the final owner commit; fix findings and repeat affected validation/review.
- Hand off the exact owner commit for serial manager admission into the rolling accumulation PR. Do not create a per-batch PR or edit the manager-owned branch.

## Boundaries

This is a projection ownership refactor only. Keep Run detail's already-loaded query and person detail's selected-person query semantics distinct. Stop and refresh if the current source or tests show a different status, ordering, expiry or recipient contract. No simulation behavior, model evaluation, Run execution, provider call, schema or migration change is in scope.
