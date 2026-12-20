# Housekeeping cleaning-task choice extraction JIT

Status: Draft for exact-candidate review
Current main: `a532f7ee73a948fc83c2aeb7ef3d65a41eef188c`
Owner candidate: `1ac508595c371d21472b01f9a5e40b69a0af91cb`
Workstream: [hotel operations service-domain decomposition](hotel-operations-service-domains-workstream-jit.md)

## Objective and source boundary

Move only the housekeeper room-cleaning candidate selector `_select_room_cleaning_task` from `world.services` to `world.housekeeping.task_choices`. Preserve `world.services._select_room_cleaning_task` as a wrapper so existing imports and callers continue working. Keep all callers, decision composition, task claim writes, and Run transaction ownership unchanged. This is a behavior-preserving domain extraction; do not alter daily demand, visit/access, cleaning-window, rollover, generic task, or engine behavior.

The current selector in `world/services.py` checks for an existing task owner, the 06:00-18:00 cleaning window, task status/availability/expiry, overdue room priority, housekeeper job, room knowledge/access, personal deferral, route reachability, voluntary-work permission, and schedule/break fit. It performs `select_for_update()` on candidate rows and therefore remains inside its existing caller transaction. `_apply_boundary` passes the selector to `StaffCategoryOfferCollaborators`; its direct cleaning-task choice path also calls the service lookup. Preserve these lookup sites.

The housekeeping domain already has `world.housekeeping.demand` and `world.housekeeping.visits`. `world.housekeeping.task_choices` is a cohesive home for this remaining domain-specific selection logic. Keep shared policy primitives `route_between`, `staff_task_fits_schedule_window`, and `run_schedule_for` in their current owners and inject their service-boundary callables into the internal selector. The new module must not import `world.services`.

## Current shared runtime and domain-specific contracts

This source map is for future SimPy work, not a request to build a shared operation framework:

- Both meals and room cleaning use the same Run-owned `EngineRuntime` and detached per-boundary state. SQL state, revision/fencing, event sequencing, snapshots, and boundary atomicity stay with the current Run/runtime coordinators.
- Both use persisted `StaffTask` ownership and `Activity` progress, including current owner, status, due/remaining duration, and causal task/activity events. Generic staff eligibility, one-active-task ownership, routing, schedule fit, task/activity transition ordering, and same-time event settlement are common needs for any later runtime work.
- Meal service adds `MealRequest`, `MealPreparation`, `MealCookSlot`, independent preparation attempts and original per-order deadlines, slot occupancy, FIFO reassignment, and unattended burn/retry outcomes under ADR-0029/0034/0056. `_apply_meal_preparation_boundary` reconciles those results with the generic cook task after the engine result.
- Housekeeping adds daily 06:00 demand selection/replacement and missed-clean history in `world.housekeeping.demand`; `RoomVisitRequest` and private occupant responses in `world.housekeeping.visits`; room-specific consent/access, a distinct response deadline, and a service activity after arrival. Cleaning uses generic staff-task/activity progress and completion rather than meal slots or order attempts. Do not fold visit consent or daily demand replacement into a kitchen lifecycle abstraction.
- Exact continuation, rebuild/restart, observation-cap pause/resume, causal history, privacy, and transactional rollback are shared runtime requirements. Demand cohort selection, room-access consent, meal slot occupancy, meal burn/retry, and their event meanings remain domain-owned.

## Preserved behavior and tests

Preserve deterministic overdue-first ordering, then room code and task code; candidate eligibility and exclusion order; exact route result; shift/break-fit inputs; and `None, None` when no task is eligible. Do not change whether a voluntary choice is allowed off shift, and do not make duty acceptance forced by job title.

Current tests use the compatibility import from `world.services`. Existing coverage includes the daytime-only cleaning window and an off-shift night housekeeper's inability to volunteer. The selector's accepted overdue-first policy currently lacks a behavior assertion. Add one real selector behavior test that creates two otherwise eligible rooms where the recently-cleaned room's code sorts first in the selector's initial queryset and the overdue room's code sorts second. Pass both task codes, verify the overdue task is selected, then demonstrate the test fails when the overdue sort priority is removed (the recent room will be first); restore the implementation and rerun it. Do not add a test for module placement or imports.

Search all imports and monkeypatch targets before editing. At this base, `_select_room_cleaning_task` has one service import in `world/test_services.py`, its two service callsites, and a passed callback in the category-offer coordinator. Preserve the service wrapper and callback identity; no caller should move or change.

## Validation and handoff

Run the new overdue-priority test red under the targeted mutation and green after restoration, then the focused staff-work/housekeeping/category-offer suites and full Django suite. The local Windows worktree lacks `mysqldump`; if `--parallel 4` cannot create clones, report that setup failure separately and complete the full suite serially through `python tools/run.py worktree-python -- manage.py test --keepdb`. Run Django checks, migration drift, Ruff on the new module and changed tests, compileall, diff checks, and current-base exact-diff review. There are no model/schema/API changes or live Run/provider/model calls.

Keep the Run/Boundary transaction and generic staff-task/event/runtime ownership as described in [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), and [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md). Hand reviewed owner commits to the manager for rolling PR #360; do not create a per-batch PR or edit the manager-owned shared branch.
