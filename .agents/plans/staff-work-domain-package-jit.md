# Shared staff-work domain package JIT

Status: Implementation and refreshed JIT review PASS at `134e5a8adef29ac90f3e389e66de48a03d1cab6b`; rebased onto current main `9ca062fbc5092b74cb126509557bb93deccf4618`, whose tree matches the reviewed integration head
Exact current integration base: `9ca062fbc5092b74cb126509557bb93deccf4618`
Rolling integration target: next manager-owned accumulation PR; PR #360 merged into main at `9ca062fbc5092b74cb126509557bb93deccf4618`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective

Move the existing cross-domain staff-work feasibility, task/offer choice operations, and payload projection code under a `world.staff_work` feature package. This is a behavior-preserving path consolidation. Shared staff eligibility and claims remain a dedicated owner across hotel domains; this does not create a generic operation framework or change task policy.

## Source and import map

At the exact candidate base:

- `world/staff_work.py` owns `staff_task_fits_schedule_window`, imported by `world.services`, `world.rules`, and `world.test_staff_work`.
- `world/staff_work_task_choices.py`, `world/staff_work_offer_choices.py`, and `world/staff_work_category_offer_choices.py` own typed choice operations and collaborator/result records. `world.services` imports these at module load and retains the calls and public patch lookups.
- `world/staff_work_payloads.py` owns `_staff_task_payload` and `_staff_work_offer_payload`; `world.people.projections`, `world.runs.people_projection`, `world.runs.projections`, and the `world.services` compatibility surface import these names.
- A repository-wide Python source search finds no test or production monkeypatch of these flat staff-work module paths. The service coordinator's existing `world.services` lookups and test patch points remain in place.
- PR #360 merged at `9ca062fb`; its final source tree is identical to reviewed head `134e5a8a`. It includes the staff-room co-allocation response and housekeeping task-choice extractions, person-history batches, and a kitchen preparation-boundary persistence extraction. The service changes are in `_apply_boundary` response branches, `_apply_meal_preparation_boundary`, and lower compatibility imports. The shared staff-work choice modules, their coordinator callsites, pure helper, and payload functions remain unchanged on main; this candidate moves them under `world.staff_work`.

## Bounded package layout

Create `world/staff_work/` with:

- `__init__.py` exporting the existing `staff_task_fits_schedule_window` name from `eligibility.py`.
- `eligibility.py` containing the existing pure schedule-window helper unchanged.
- `task_choices.py`, `offer_choices.py`, and `category_offer_choices.py` containing the current flat modules' code unchanged.
- `projections.py` containing the existing task and category-offer payload helpers unchanged.

Keep `world.staff_work` as the same import path and public helper through the package `__init__.py`. Preserve the old flat choice and payload paths as explicit re-export facades for compatibility. Update first-party imports in `world.services`, `world.people.projections`, `world.runs.people_projection`, and `world.runs.projections` to the package modules. Keep all service-boundary names (`apply_staff_task_offer_choice`, `apply_staff_work_task_choice`, `apply_staff_category_offer_choice`, their collaborator records, payload helpers, and schedule-window helper) available from `world.services` where they are available today.

The package modules must not import `world.services`. Continue to receive coordinator callbacks and collaborators through the existing typed arguments. Keep Run/Boundary transaction, lock, revision/fence, event sequence, history, and command receipt ownership with the current caller. Do not change query locking, eligibility order, event ordering, option/error payloads, task writes, or payload shapes.

## Validation and stop conditions

This is a move plus compatibility-import update; it does not add behavior or schema/API changes. Existing persisted staff task and offer behavior tests are the evidence. Do not add tests that assert module placement or exact import shape. Run `world.test_staff_work`, `world.test_staff_offers`, `world.test_services.StaffWorkOpportunityTests`, and the relevant person/run projection tests, then repository validation and exact-diff review. Any test setup limitation should be separated from behavioral results.

Stop and report if an actual import/patch consumer depends on module-local monkeypatch behavior that cannot be preserved by the facade, or if the `world.staff_work` package conversion changes an established serialized, application, or runtime contract. Otherwise keep the change limited to the paths above and hand reviewed commits to the manager for PR #360 integration.
