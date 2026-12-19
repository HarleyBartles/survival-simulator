# Hotel operations service-domain decomposition workstream JIT

Status: current-base workstream JIT for behavior-preserving extraction from `world.services`. Source base: manager integration commit `be5a5b963e36afa60dc541d30eb28d722a9cc471`. This JIT authorizes only the first bounded implementation batch below; later boundaries require a refreshed JIT. No product behavior, API, schema, migration, provider or Run behavior change is in scope.

## Objective and ownership map

Move cohesive hotel-operation persistence and policy out of `world.services` where the current call graph supports a one-way dependency. Keep RunRuntime and SQL boundary orchestration in their existing owners. At this base the useful boundaries are:

| Operation | Current domain owner | Retained `world.services` responsibility |
| --- | --- | --- |
| Restaurant seating and table inventory | `world.restaurant.seating`, `world.restaurant.tables` | Compose persisted claims, snapshot inputs, event persistence and the Run-owned advance transaction. |
| Meal preparation assignment and attempt persistence | `world.kitchen.preparations` | `_apply_meal_preparation_boundary` reconciles cooking outcomes with generic staff-task/activity completion; `advance_run` owns the fenced SQL boundary. |
| Daily guest-room demand | `world.housekeeping_demand` | `_ensure_housekeeping_work` is the legacy import/call facade; `advance_run` calls it inside its existing locked transaction. The prior extraction is integrated at this base. |
| Shared staff-work vocabulary and projection | `world.staff_work`, `world.staff_work_payloads`, `world.service_domains.staff_profile_projections` | Run-bound offer/claim/release decisions, authorization and response assembly. Engine schedule transitions remain engine-owned. |
| Room-visit read payloads | `world.service_domains.room_visit_projections` | API snapshot assembly and person-specific inclusion/filtering. |
| Room-visit operation lifecycle | Still in `world.services` | First implementation batch below extracts request creation and cleaning-specific transition helpers, leaving the general boundary and Run coordinators in place. |

`world.services` remains the compatibility surface for existing callers. `advance_run` remains the owner of the Run lock, expected revision, RunRuntime lease/fencing checks, engine-result ordering and atomic persistence. `_apply_boundary` remains the owner of Run-before-Boundary lock order, current revision checks, saved-answer application, activity-history emission and atomic decision commit. Domain helpers may persist their existing operation rows and causal events only within the transaction boundary they have today; they must not create a new independently committed workflow or SimPy authority.

## Shared application-service foundation

The manager and Session 3 have recorded a proposal for a Run unit of work (`RunOperationContext` / `run_unit_of_work`), an explicit boundary-apply context, and named ordered history writers. That foundation is not implemented at this exact base. This batch does not invent or duplicate it. Preserve the present `create_room_visit_request` atomic/Run-lock/revision behavior and the current ordered `WorldEvent`/owner-scoped `Evidence` writes behind the `world.services` compatibility facade. Keep event-sequence and causal inputs explicit at callsites. Revisit adoption only in a later exact-base JIT after the concrete shared interface is integrated and independently reviewed.

## First implementation batch: room-visit request and cleaning transitions

Create `world.housekeeping_visits` for these existing operation helpers:

- `create_room_visit_request`, including `_record_room_visit_experience` and the empty-room/occupied-room arrival behavior;
- `_cleaning_window_open`;
- `_release_cleaning_task` and `_release_room_visit_task`;
- `_record_cleaning_window_skip`.

Keep the same names importable from `world.services` as compatibility bindings. Do not import `world.services` from the new module. Keep the public `world.services.create_room_visit_request` signature unchanged as a facade; pass the existing `OPEN_ACTIVITY_STATUSES` value into the internal operation so the new module does not depend on `services.py` or duplicate the status set. Preserve the operation's `transaction.atomic`, Run-first lock, requester/task/activity/occupant locks, validation errors, response rows, owner-scoped Evidence, Run revision update and return value. Its current production caller remains the `RoomVisitEventName.ARRIVED` branch in `advance_run`; service/API tests import the compatibility name. `_record_room_visit_experience` also serves `advance_run`'s persisted expired-visit outcome (around the deadline reconciliation at line 8199) and several `_apply_boundary` consent/refusal outcomes. Keep those existing service lookups resolving to the new writer without changing event order. The decision coordinator continues to choose event sequence, causal decision, event payload, retry owner and history projection.

Preserve exact event order and payloads for empty-room service start, `RoomVisitEventName.REQUESTED`, interruption of present occupants, closed-window `SKIPPED` plus optional `ActivityEventName.CANCELLED`, and refusal/key/consent/timeout handling. Preserve participant-only actors and Evidence, private responses, no inference from silence, one pending visit per task, cleaning-window half-open bounds, task cooldown/release and existing causal links. No model/schema/API changes, no new product semantics, and no broader task framework.

Compatibility is required for `from world.services import create_room_visit_request` and current internal helper names. Tests patch `world.services.Evidence.objects.create` to prove rollback after an evidence failure; the moved module must use the same Django model/manager so this injection still reaches the write. Existing test imports through `world.services` must continue to resolve. Search every import and patch target again immediately before the source move; if a helper is patched at its lookup site, preserve that lookup behavior or leave that helper in `services.py` and explain the narrower boundary.

## Evidence and behavior acceptance

The accepted rules are in [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0023](../../docs/decisions/0023-persist-scoped-room-visit-requests.md), [ADR-0030](../../docs/decisions/0030-active-role-obligations-for-demand-backed-work.md), [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md), and [ADR-0053](../../docs/decisions/0053-run-owned-simpy-runtime.md). The daily-demand operation remains as defined by [ADR-0010](../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0040](../../docs/decisions/0040-category-level-housekeeping-work.md) and the existing housekeeping tests. The exact-base [invariants](../../docs/v2/simulation-invariants.md), [feature map](../roadmaps/version-two/feature-map.md) and [roadmap](../roadmaps/version-two/roadmap.md) remain governing.

Current behavioral coverage includes:

- `world/test_services.py`: current-time room arrival, no-occupant cleaning start, requested visit and private present-guest decisions, consent/refusal, exact response deadline, work-key entry, cleaning-window close, only-present guest interruption, rollback when Evidence persistence fails, and end-to-end cleaning/task completion;
- `world/test_api.py`: room-visit creation through a service imported from the compatibility module and public snapshot/API serialization;
- `world/test_history_api.py` and `world/service_domains/room_visit_projections.py`: owner/requester projections and event-derived latest outcomes.

Run the focused room-visit/housekeeping tests before and after the move. Do not add a test that merely asserts imports or function placement. If the existing tests do not fail when an externally visible behavior is deliberately broken, add only the smallest behavior assertion that closes that demonstrated gap, prove its failure before restoring the implementation, and keep the test on the real caller path. The current rollback injection must still fail at `world.services.Evidence.objects.create` and leave the visit/evidence/Run revision transaction unchanged.

## Shared-owner overlap and sequencing

- Session 3's active goal audits Run lifecycle and boundary application in `world.services`; its current candidate symbols are `continue_run`, `_next_event_sequence`, `_record_observation_window_started`, and `create_run_runtime`. This batch does not move `advance_run`, `resolve_decisions`, `freeze_decisions`, `_apply_boundary`, Run/Boundary lock code, provider work, or activity-history coordination. The `advance_run` room-visit callsites and the visit helpers are distinct from Session 3's currently named symbols, though they share `world/services.py` and the future service-facade boundary. The exact typed operation-context/history-writer interface is being reconciled with Session 3; preserve the current helpers behind the compatibility facade and adapt only to the concrete shared interface they publish.
- Session 4's active goal is planning a reception-history payload projection. Existing `world.service_domains.room_visit_projections` owns room-visit response DTO helpers. This batch does not edit that projection module, `_snapshot`, `serialize_person`, `serialize_run`, reception request state, or Session 4's tests. Their current planned projection symbols are disjoint from the room-visit persistence helpers above.
- Shared-file overlap is merge order. Before commit, inspect the live owner cards and diff for changed symbols, then rebase/refresh the JIT and re-review if the shared base or any of these contracts changed.

## Validation and handoff

1. Refresh this JIT and the parent sequence to the actual shared head before implementation; preserve the source map above and update any stale exact-base or sequence statements.
2. Obtain fresh-context exact-plan review before source edits. Fix findings and re-review the exact corrected plan.
3. Apply the scope above with the smallest source/test diff. No change to models, migrations, OpenAPI, API response bodies, routes, RunRuntime, event vocabulary, or simulation mechanics.
4. Run focused room-visit/housekeeping behavior tests, then the full Django suite with `--parallel 4`, applicable Django/migration/static checks, and `git diff --check`. Owner-isolated BAU test resources are allowed and must be cleaned and verified.
5. Run a fresh independent read-only review of the exact final commit and fix findings before handing commits to the manager. No separate PR to main; do not edit the shared integration branch.

The workstream clears when a reviewed, validated operation batch and its exact commits are handed to the manager for consolidated integration, or when a concrete unresolved contract issue is identified with evidence and no safe scope remains.
