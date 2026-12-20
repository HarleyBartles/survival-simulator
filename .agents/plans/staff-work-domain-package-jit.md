# Shared staff-work domain package JIT

Status: Original plan PASS at `29a1233527485a46482a2478544fd7121bc14797`; refreshed JIT and implementation diff PASS against `134e5a8adef29ac90f3e389e66de48a03d1cab6b`
Exact current integration base: `134e5a8adef29ac90f3e389e66de48a03d1cab6b`
Rolling integration target: manager-owned PR #360 at `134e5a8adef29ac90f3e389e66de48a03d1cab6b`, based on main `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective

Move the existing cross-domain staff-work feasibility, task/offer choice operations, and payload projection code under a `world.staff_work` feature package. This is a behavior-preserving path consolidation. Shared staff eligibility and claims remain a dedicated owner across hotel domains; this does not create a generic operation framework or change task policy.

## Source and import map

At the exact candidate base:

- `world/staff_work.py` owns `staff_task_fits_schedule_window`, imported by `world.services`, `world.rules`, and `world.test_staff_work`.
- `world/staff_work_task_choices.py`, `world/staff_work_offer_choices.py`, and `world/staff_work_category_offer_choices.py` own typed choice operations and collaborator/result records. `world.services` imports these at module load and retains the calls and public patch lookups.
- `world/staff_work_payloads.py` owns `_staff_task_payload` and `_staff_work_offer_payload`; `world.people.projections`, `world.runs.people_projection`, `world.runs.projections`, and the `world.services` compatibility surface import these names.
- A repository-wide Python source search finds no test or production monkeypatch of these flat staff-work module paths. The service coordinator's existing `world.services` lookups and test patch points remain in place.
- PR #360 includes the staff-room co-allocation response and housekeeping task-choice extractions, person-history batches, and a kitchen preparation-boundary persistence extraction. At exact head `134e5a8a`, its `world.services` changes are in `_apply_boundary` response branches, `_apply_meal_preparation_boundary`, and lower compatibility imports. It does not change the staff-work choice modules, their coordinator callsites, the pure helper, or staff-work payload functions. The package import edits in this owner candidate remain separate from those integrated hunks.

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
