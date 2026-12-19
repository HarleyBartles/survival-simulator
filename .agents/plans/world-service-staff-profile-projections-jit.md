# Staff profile and schedule read-projections extraction JIT

## Status and exact base

- Status: reviewed implementation JIT. Fresh independent and manager exact-plan reviews passed before source/test edits; implementation is underway within the bounded scope below.
- Audit base: manager integration branch `codex/repo-decomposition-integration@098d5010b2327e4ccd3d5a91a9350d2468a291f9`.
- Audit date: 2026-12-19.
- This is a behavior-preserving extraction. It does not change the staff contract, decision inputs, HTTP response shape, schedules, task eligibility, Run ownership, or persistence.
- The existing `world.staff_work_payloads` module owns `_staff_task_payload` and `_staff_work_offer_payload`; those helpers and their tests are excluded.

## Purpose and selected boundary

Move the three person staff-profile/schedule projection helpers from `world/services.py` into `world/service_domains/staff_profile_projections.py`:

- `_staff_profile(person, simulation_time=LIVE_START, run_schedule=None)` at lines 422-457.
- `_staff_profile_payload(person)` at lines 460-464.
- `_staff_schedule_projection(person, simulation_time, run=None)` at lines 467-491.

Keep `_person_state` (lines 394-419), `serialize_run` (starting at line 8502), and `serialize_person` (starting at line 8728) in `world/services.py`. Preserve the historical service import names with an additive compatibility import after the existing module-tail compatibility imports (currently lines 8916-8918). `_person_state` and both serializers continue calling the same names at the same call sites.

This is a one-way read/projection module. It may import the relevant typed job/profile/schedule definitions from `world.codex`, `LIVE_START` and `SECONDS_PER_DAY` from `world.scenario_contract`, `Person` from `world.models`, and `run_schedule_for` from `world.run_schedule`. It must not import `world.services`, `world.staff_work_payloads`, views, the engine, RunRuntime, or providers. Keep caller-side queryset selection and relation loading in services.

## Accepted contracts

- [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), as amended by [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), keeps work agency, role identity, and coworker privacy explicit. Project only the decision owner's role and direct supervisor; do not infer authority from trust or leak coworkers' live state.
- [ADR-0025](../../docs/decisions/0025-recurring-staff-shift-schedules.md), as narrowly amended by [ADR-0056](../../docs/decisions/0056-meal-window-duty-and-cooking-takeover.md), keeps typed per-person schedule identity and logical-time-derived shift/break state. ADR-0056's duty extension is a meal-window task-eligibility exception; this projection move must not change that exception or imply generic overtime.
- ADR-0015 is superseded by ADR-0030. Retain only its compatible direct-report contract through the accepted current decisions.

## Exact source and caller map

At the audit base, `_staff_profile` builds a typed `StaffProfile` from the person's catalogued job and direct supervisor, and optionally adds the current typed schedule context when `simulation_time` is not `None`. `_staff_profile_payload` calls it with `simulation_time=None` and serializes that profile in JSON mode. `_staff_schedule_projection` resolves the per-Run schedule with `run_schedule_for(run)`, derives duty and remaining shift from `staff_duty_context`, and projects the shift label, duty state, and current/next break window. The current API permits changed staff-break overrides only from 18:00 onward; the existing `overnight_cook_late` schedule can validly move from 21:00-22:00 to 22:00-23:00.

The functions are consumed through two behavior paths:

- `_person_state` calls `_staff_profile` to build the decision owner's typed person state.
- `serialize_run` and `serialize_person` call `_staff_profile_payload` and `_staff_schedule_projection` for their existing staff profile/schedule fields.

The existing `world/test_staff_identity.py` imports `_staff_profile` from `world.services`, so retain that binding. Its `StaffIdentityTests` cover the person-owned profile, catalogued display values, role-specific absence, and rejection of an out-of-Run supervisor. `world/test_api.py::HotelRunApiTests.test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet` exercises day/night shift boundaries, break output, and the guest decision-packet exclusion. It does not exercise a per-Run staff-break override reaching the API projection: the test uses the default Run schedule, and the other API schedule test checks persistence without inspecting `staff_schedule`. Extend the existing test with a persisted `overnight_cook_late` override from 21:00-22:00 to 22:00-23:00, then assert that `staff-cook-4` reports the current break at 22:30 and projects the 22:00/23:00 window. This satisfies the API's after-18:00 override rule without altering the existing day/night receptionist assertions. Preserve these tests and their service import paths. The source scan found no direct patch target for the three helper names.

## Contracts to preserve

- Keep all job title and department values derived from `STAFF_JOB_DEFINITIONS`; do not duplicate catalog data.
- Preserve manager/no-supervisor validation, required direct supervisor for other staff, same-Run staff-roster validation, expected reporting job, self-reporting rejection, and existing error behavior.
- Preserve the typed `StaffProfile` and `StaffSupervisor` values, including only the decision owner's direct supervisor. Do not add coworkers' live needs, activity, location, schedule, or hidden knowledge to decision context.
- Keep `_staff_profile_payload`'s `simulation_time=None` behavior and its exact JSON shape.
- Keep schedule evaluation based on the selected person's persisted schedule code, the Run's resolved schedule/break overrides, and logical simulation time. Preserve `staff_duty_context` boundaries, including overnight shifts, current break availability, next break date, and existing projected keys/values.
- Keep guests without a staff profile or staff schedule in decision context. Do not change any HTTP field names, serializer query ownership, API exposure, migrations, model labels, Run state, event history, task eligibility, or provider behavior.
- Do not change the shared two-mapper `world.staff_work_payloads` module or its compatibility imports.

## Validation and acceptance

1. The three moved helper bodies preserve behavior. Existing relevant tests pass: `world.test_staff_identity.StaffIdentityTests` and `world.test_api.HotelRunApiTests.test_operator_schedule_projection_tracks_shift_boundaries_without_leaking_rota_to_guest_packet`.
2. Service callers continue resolving `_staff_profile`, `_staff_profile_payload`, and `_staff_schedule_projection` through `world.services`; `_person_state` and both serializers remain unchanged.
3. Existing assertions continue to distinguish staff from guests, staff's own supervisor from unrelated people, day and overnight shift boundaries, and break windows. The extended API test verifies the valid `overnight_cook_late` Run override is projected at 22:30; a mutation that omits the Run schedule must fail that assertion, then be restored.
4. The new module has no import cycle and does not perform writes. No API/schema/migration/ADR change is introduced.
5. Review the final exact diff and run the repository-required owner validation for Django source changes. Add a behavior test only if the source audit identifies a genuine uncovered behavior contract; prove that assertion can fail because the behavior is missing. Do not add import-string or file-shape tests.

## Stop conditions

Stop for a fresh manager/product decision if the move needs changes to staff reporting/privacy, catalog identity, per-Run schedule semantics, task eligibility, persistence, public API shape, or runtime ownership. Stop if extracting these helpers requires moving `_person_state`, serializers, roster definitions, staff work payload mappers, or broad `world.services` imports. If another owner claims the exact source or compatibility-import hunk, coordinate the concrete hunk and serialize only that edit; continue read-only work meanwhile.
