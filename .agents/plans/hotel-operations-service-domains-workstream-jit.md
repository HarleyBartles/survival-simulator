# Hotel operations service-domain decomposition workstream JIT

Status: refreshed current-base workstream JIT for behavior-preserving extraction from `world.services`. Source base: manager integration commit `4ed5bbf3051b331eee81f182cf67445eb1cca92f`. Since the room-visit batch was integrated at `55836e2`, PR #356 added a disjoint API-projection split into `world.api.projections.people` and `.runs`, replacing one bottom-of-file service import. No kitchen, housekeeping, Run transaction or event behavior changed. This JIT routes the next cohesive kitchen task-demand batch and the housekeeping package grouping. No product behavior, API, schema, migration, provider or Run behavior change is in scope.

## Objective and ownership map

Move cohesive hotel-operation persistence and policy out of `world.services` where the current call graph supports a one-way dependency. Keep RunRuntime and SQL boundary orchestration in their existing owners. At this base the useful boundaries are:

| Operation | Current domain owner | Retained `world.services` responsibility |
| --- | --- | --- |
| Restaurant seating and table inventory | `world.restaurant.seating`, `world.restaurant.tables` | Compose persisted claims, snapshot inputs, event persistence and the Run-owned advance transaction. |
| Meal preparation assignment and attempt persistence | `world.kitchen.preparations` | `_apply_meal_preparation_boundary` reconciles cooking outcomes with generic staff-task/activity completion; `advance_run` owns the fenced SQL boundary. |
| Daily guest-room demand | `world.housekeeping_demand` at this base | `_ensure_housekeeping_work` is the legacy import/call facade; `advance_run` calls it inside its existing locked transaction. The prior extraction is integrated. |
| Shared staff-work vocabulary and projection | `world.staff_work`, `world.staff_work_payloads`, `world.service_domains.staff_profile_projections` | Run-bound offer/claim/release decisions, authorization and response assembly. Engine schedule transitions remain engine-owned. |
| Room-visit read payloads | `world.service_domains.room_visit_projections` | API snapshot assembly and person-specific inclusion/filtering. |
| Housekeeping demand and room-visit lifecycle | `world.housekeeping_demand`, `world.housekeeping_visits` at this base | This batch groups both under `world.housekeeping.{demand,visits}` and retains the flat modules as import facades; `world.services` keeps current call/patch names and Run/decision orchestration. |
| Kitchen task demand | Still in `world.services` as `_ensure_meal_work` | Next batch moves pending-order work-opportunity creation into `world.kitchen.task_demand`; `advance_run` remains the locked/fenced caller. |

Keep the existing `world.restaurant` and `world.kitchen` packages: each already owns cohesive runtime/resource and persistence code with stable direct imports. `world.restaurant_tables` and `world.restaurant_seating` are compatibility facades used by scenario setup, the profiler and tests; preserve them while internals remain package-owned. Put the two existing housekeeping operation modules under `world.housekeeping.demand` and `world.housekeeping.visits`, and retain `world.housekeeping_demand` / `world.housekeeping_visits` as thin re-export facades. The code search found current service imports through those old paths and no test direct import of either module; keep those paths anyway for compatibility. Reception currently has no domain package; introduce `world.reception` when a first reception state-transition operation is extracted, while leaving read-side owner/requester projections in `world.service_domains` / `world.api_projections`. Staff task offers and claims span all four services, so keep cross-domain mechanics in a separate staff-work operation owner rather than nesting them under one service or creating a generic hotel bus. Retain `world.staff_work` for shared definitions and schedule-fit policy and `world.staff_work_payloads` for payload construction. Any module move must leave the `world.services` facade and established `world.*` import/patch points intact until a separately reviewed compatibility migration proves they can be removed.

`world.services` remains the compatibility surface for existing callers. `advance_run` remains the owner of the Run lock, expected revision, RunRuntime lease/fencing checks, engine-result ordering and atomic persistence. `_apply_boundary` remains the owner of Run-before-Boundary lock order, current revision checks, saved-answer application, activity-history emission and atomic decision commit. Domain helpers may persist their existing operation rows and causal events only within the transaction boundary they have today; they must not create a new independently committed workflow or SimPy authority.

## Shared application-service foundation

The manager and Session 3 have recorded a proposal for a Run unit of work (`RunOperationContext` / `run_unit_of_work`), an explicit boundary-apply context, and named ordered history writers. That foundation is not implemented at this exact base. This batch does not invent or duplicate it. Preserve the present `create_room_visit_request` atomic/Run-lock/revision behavior and the current ordered `WorldEvent`/owner-scoped `Evidence` writes behind the `world.services` compatibility facade. Keep event-sequence and causal inputs explicit at callsites. Revisit adoption only in a later exact-base JIT after the concrete shared interface is integrated and independently reviewed.

## Completed batch: room-visit request and cleaning transitions

Create `world.housekeeping_visits` for these existing operation helpers:

- `create_room_visit_request`, including `_record_room_visit_experience` and the empty-room/occupied-room arrival behavior;
- `_cleaning_window_open`;
- `_release_cleaning_task` and `_release_room_visit_task`;
- `_record_cleaning_window_skip`.

Keep the same names importable from `world.services` as compatibility bindings. Do not import `world.services` from the new module. Keep the public `world.services.create_room_visit_request` signature unchanged as a facade; pass the existing `OPEN_ACTIVITY_STATUSES` value into the internal operation so the new module does not depend on `services.py` or duplicate the status set. Preserve the operation's `transaction.atomic`, Run-first lock, requester/task/activity/occupant locks, validation errors, response rows, owner-scoped Evidence, Run revision update and return value. Its current production caller remains the `RoomVisitEventName.ARRIVED` branch in `advance_run`; service/API tests import the compatibility name. `_record_room_visit_experience` also serves `advance_run`'s persisted expired-visit outcome (around the deadline reconciliation at line 8199) and several `_apply_boundary` consent/refusal outcomes. Keep those existing service lookups resolving to the new writer without changing event order. The decision coordinator continues to choose event sequence, causal decision, event payload, retry owner and history projection.

Preserve exact event order and payloads for empty-room service start, `RoomVisitEventName.REQUESTED`, interruption of present occupants, closed-window `SKIPPED` plus optional `ActivityEventName.CANCELLED`, and refusal/key/consent/timeout handling. Preserve participant-only actors and Evidence, private responses, no inference from silence, one pending visit per task, cleaning-window half-open bounds, task cooldown/release and existing causal links. No model/schema/API changes, no new product semantics, and no broader task framework. The reviewed implementation is in shared PR #356 at `55836e2271d642746eeaebd50c06dc5da23ab8b7`; the source batch is already exact-reviewed and its final-source full serial Django suite passed 985/985.

## Next implementation batch: kitchen task demand

Move the existing `_ensure_meal_work` body from `world.services` into `world.kitchen.task_demand.ensure_meal_work`. This operation creates bounded cook task opportunities for pending, unassigned meal demand. Keep the `world.services._ensure_meal_work` function as the compatibility entry point. Inject the current `_adjacency`, `run_schedule_for`, and `_meal_task_start_event` lookups into the domain function so tests or callers patching service globals still reach the same collaborators and the new module has no `world.services` dependency. `route_between` and the activity-interruptibility predicate may come from their current direct domain owners.

Do not move the caller in `advance_run` (currently near line 7958), add a new atomic block or lock, or move the existing Run transaction/fence/revision owner. Preserve the current early return when no pending demand exists, schedule/meal-occurrence grouping, occupied-cook exclusion, free-slot/task coverage math, event sequence, actor set and causal link, task key/expiry, and returned affected-cook codes. Keep `_meal_occurrence_bounds` and `_rostered_for_meal_task` at their existing service lookup sites in this batch; they participate in cross-domain D1/task processing and their change is not required by the bounded demand-creation operation. No new product semantics or model/API changes.

Existing behavior coverage is in `world/test_services.py::MealServicePersistenceTests`, `world/test_services.py::StaffWorkOpportunityTests`, and `world/test_staff_offers.py`; these call `_ensure_meal_work` through `world.services` and cover demand sizing, occurrence identity, task capacity, actor visibility, and no-demand behavior. Preserve those paths and run them after extraction. Add a test only if a deliberately broken external behavior demonstrates an uncovered gap; prove that failure before restoring the behavior. Do not add a placement/import-shape test.

Compatibility is required for `from world.services import create_room_visit_request` and current internal helper names. Tests patch `world.services.Evidence.objects.create` to prove rollback after an evidence failure; the moved module must use the same Django model/manager so this injection still reaches the write. Existing test imports through `world.services` must continue to resolve. Search every import and patch target again immediately before the source move; if a helper is patched at its lookup site, preserve that lookup behavior or leave that helper in `services.py` and explain the narrower boundary.

## Evidence and behavior acceptance

The accepted rules are in [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md), and [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md). The daily-demand operation remains as defined by [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md) and the existing housekeeping tests. The exact-base [invariants](../../docs/v2/simulation-invariants.md), [feature map](../roadmaps/version-two/feature-map.md) and [roadmap](../roadmaps/version-two/roadmap.md) remain governing.

Current behavioral coverage includes:

- `world/test_services.py`: current-time room arrival, no-occupant cleaning start, requested visit and private present-guest decisions, consent/refusal, exact response deadline, work-key entry, cleaning-window close, only-present guest interruption, rollback when Evidence persistence fails, and end-to-end cleaning/task completion;
- `world/test_api.py`: room-visit creation through a service imported from the compatibility module and public snapshot/API serialization;
- `world/test_history_api.py` and `world/service_domains/room_visit_projections.py`: owner/requester projections and event-derived latest outcomes.

Run the focused room-visit/housekeeping tests before and after the move. Do not add a test that merely asserts imports or function placement. If the existing tests do not fail when an externally visible behavior is deliberately broken, add only the smallest behavior assertion that closes that demonstrated gap, prove its failure before restoring the implementation, and keep the test on the real caller path. The current rollback injection must still fail at `world.services.Evidence.objects.create` and leave the visit/evidence/Run revision transaction unchanged.

## Shared-owner overlap and sequencing

- Session 3's current RunUnitOfWork diff is limited to new `world/run_unit_of_work.py`, continuation adoption in `world/run_lifecycle.py`, and the `_apply_boundary` setup/lock/revision hunk in `world/services.py`. Session 3 confirmed it does not claim `_ensure_meal_work`, the `advance_run` caller, or the kitchen task-demand helper/import collaborators. Keep these exact source/test hunks disjoint and preserve current transaction/fence behavior until the UoW is integrated and reviewed.
- Session 4 owns API projections. Existing `world.service_domains.room_visit_projections` and `world.api_projections` remain read-side owners; this kitchen task-demand batch does not edit serializers, `_snapshot`, reception state, or Session 4's tests.
- Shared-file overlap is merge order. Before commit, inspect the live owner cards and diff for changed symbols, then rebase/refresh the JIT and re-review if the shared base or any of these contracts changed.

## Validation and handoff

1. Keep the source base pinned to current shared integration `4ed5bbf3051b331eee81f182cf67445eb1cca92f`, inspect the projection-only PR #356 delta recorded above, and update the parent sequence route for the completed room-visit batch and next kitchen operation.
2. Apply only the kitchen task-demand scope above with the smallest source/test diff. No change to models, migrations, OpenAPI, API response bodies, routes, RunRuntime, event vocabulary, or simulation mechanics.
3. Run `MealServicePersistenceTests`, `StaffWorkOpportunityTests`, and affected staff-offer coverage, then applicable full Django and static/migration checks. Parallel cloning is currently unavailable because this worktree lacks `mysqldump`; a serial full run with the retained owner-local test database is valid if the clone setup fails before tests. Report setup failure separately and do not treat it as test evidence. Clean and verify the owner-local helper after its last use.
4. Run a fresh independent read-only review of the exact final commit and fix findings before handing commits to the manager for consolidated integration. No separate PR to main; do not edit the shared integration branch.

The workstream clears when a reviewed, validated operation batch and its exact commits are handed to the manager for consolidated integration, or when a concrete unresolved contract issue is identified with evidence and no safe scope remains.
