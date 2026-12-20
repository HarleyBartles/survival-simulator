# Person-owned staff profile and schedule projection JIT

## Authority and exact base

This JIT records a behavior-preserving People package relocation. Its exact owner source base is current main `9ca062fbc5092b74cb126509557bb93deccf4618`, which includes merged PR #360 head `134e5a8adef29ac90f3e389e66de48a03d1cab6b`. The previous person-knowledge read adapter batch is present in this base. Owner reports fresh exact-plan and exact-diff reviews PASS and 14/14 focused tests. The candidate is integrated into manager-owned rolling PR #361; no API, query, privacy, transaction, schema, or model-label change is included.

## Source map and boundary

`world/service_domains/staff_profile_projections.py` has three cohesive person-read helpers: `_staff_profile` builds a typed, owner-visible job/reporting/schedule profile; `_staff_profile_payload` serializes the identity-only profile for operator-facing detail; `_staff_schedule_projection` derives the operator's current shift and break projection from the persisted schedule and optional Run schedule override. These helpers are already an extracted, behavior-preserving service-domain seam. The current domain-first package map places person profile projections under `world.people`, so move the module to `world/people/staff_profile_projections.py` without changing helper bodies or signatures.

`world/people/projections.py` and `world/runs/people_projection.py` call the profile payload and schedule helpers. Change those imports to `world.people.staff_profile_projections`. `world.services.py::_person_state` calls `_staff_profile` through the module's existing global compatibility binding; its bottom compatibility import block exports all three names. Update that import source path only, preserving the exported names and callable identities. The preceding person-knowledge read batch and the other PR #360 source batches are included in current main; this candidate adds only the staff-profile path changes described here.

`world/test_staff_identity.py` contains one 13-test `StaffIdentityTests` behavior group covering roster identity and supervisors, staff-only schedules and database constraints, service coverage, typed/private decision profiles, and invalid cross-run reporting. Move the whole cohesive group to `world/people/tests/test_staff_identity.py` with its assertions and existing `world.services` imports intact. The API-level per-Run schedule override and operator privacy behavior remains covered by `world/runs/tests/test_run_projection_api.py::HotelRunApiTests::test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet`, including a direct People detail request. Keep unrelated `world/test_staff_catalog.py` model/constraint tests in place.

## Scope and invariants

- Move the staff profile/schedule projection module unchanged into the People package and update its two projection callers plus the historical service compatibility import.
- Move `StaffIdentityTests` unchanged into the People test package. Add no shape-only test and no new assertion solely to prove a path or file move.
- Preserve typed job catalog titles/departments, manager/no-supervisor and direct-supervisor rules, same-Run/staff-roster validation, person privacy, persisted schedule identity, Run schedule break overrides, shift/duty calculations, and all serialized response fields and ordering.
- Keep `world.services._staff_profile`, `_staff_profile_payload`, and `_staff_schedule_projection` resolvable as the same implementations for packet builders and existing tests.
- Keep HTTP routes, API schemas, query ownership, decision transaction boundaries, model labels, migrations and pure staff/catalog contracts unchanged. Do not move Run/People serializers or engine schedule policy.

## Validation and review

- Run the moved `StaffIdentityTests` group and the targeted Run detail schedule projection test on the exact owner candidate.
- Run repository-required Django validation for the final Python source candidate, plus `manage.py check`, compileall, and diff-check. Run Ruff on the moved module and changed callers; compare `world/services.py` findings with the exact base.
- Scan tracked Python sources/tests for stale imports of `world.service_domains.staff_profile_projections` and verify the three historical service names still resolve.
- Obtain fresh independent exact-plan review before source/test edits and fresh independent exact-diff review on the frozen candidate. Revalidate and re-review after any finding-driven change.

## Stop conditions and custody

Stop if the relocation requires a schedule, reporting, privacy, API, query, transaction, model, migration or engine behavior change, or if any compatibility name cannot remain bound to the same implementation. Hand off the exact owner commits for integration into the next manager-owned rolling PR; do not create a separate per-batch PR. PR #360 is merged at `9ca062fbc5092b74cb126509557bb93deccf4618`; this staff-profile batch remains outside that merge. Keep this JIT tracked through integration of this source batch. The mixed-scope repository decomposition parent remains active and manager-owned.
