# Hotel operations service-domain decomposition workstream JIT

Status: refreshed for the rolling accumulation after PR #357 merged to main at `7e30c03e1e3d757a15df103131e4acf73b0486d8`. Party-meal, meal-wait, entrance-information and room-visit choice/resolution operations are integrated in their domain modules; the owner JITs are retired in successor PR #358 after their outcomes were confirmed on main. The next hotel-operations boundary is being refreshed against the current accumulation head. Keep room-visit creation, deadline/arrival materialization, read projections and option generation in their owners. Retain Run/Boundary transaction, lock/fence, generic event/history, refresh/receipt and service compatibility ownership. No product policy/API/schema change is intended.

## Objective and ownership map

Move cohesive hotel-operation persistence and policy out of `world.services` where the current call graph supports a one-way dependency. Keep RunRuntime and SQL boundary orchestration in their existing owners. At this base the useful boundaries are:

| Operation | Current domain owner | Retained `world.services` responsibility |
| --- | --- | --- |
| Restaurant seating and table inventory | `world.restaurant.seating`, `world.restaurant.tables` | Compose persisted claims, snapshot inputs, event persistence and the Run-owned advance transaction. |
| Meal preparation assignment and attempt persistence | `world.kitchen.preparations` | `_apply_meal_preparation_boundary` reconciles cooking outcomes with generic staff-task/activity completion; `advance_run` owns the fenced SQL boundary. |
| Daily guest-room demand | `world.housekeeping.demand` | `world.services._ensure_housekeeping_work` remains the legacy call facade; `advance_run` calls it inside its existing locked transaction. |
| Shared staff-work vocabulary and projection | `world.staff_work`, `world.staff_work_payloads`, `world.service_domains.staff_profile_projections` | Run-bound offer/claim/release decisions, authorization and response assembly. Engine schedule transitions remain engine-owned. |
| Room-visit read payloads | `world.service_domains.room_visit_projections` | API snapshot assembly and person-specific inclusion/filtering. |
| Housekeeping demand and room-visit lifecycle | `world.housekeeping.{demand,visits}` | The flat modules remain import facades; `world.services` keeps current call/patch names and Run/decision orchestration. |
| Reception queue and service-task creation | `world.reception.service_queue` (integrated at `eb196229`) | `world.services` retains compatibility wrappers for FIFO task creation and queued-request slot eligibility; Run lock/transaction stays caller-owned. |
| Reception request wait/leave choice | `world.reception.service_choices` (integrated at `ca841868`) | `_apply_boundary` retains boundary coordination, event sequencing, atomic commit, history/queue refresh and its `world.services` entry point. |
| Direct cross-domain task offer choice | Candidate `world.staff_work_offer_choices` | `_apply_boundary` retains Run/Boundary ownership, generic decision application, coordinator effect application, boundary history and retry-owner freezing. |
| Kitchen task demand | `world.kitchen.task_demand` | `world.services._ensure_meal_work` remains the compatibility wrapper; `advance_run` remains the locked/fenced caller. |

Keep the existing `world.restaurant` and `world.kitchen` packages: each already owns cohesive runtime/resource and persistence code with stable direct imports. `world.restaurant_tables` and `world.restaurant_seating` are compatibility facades used by scenario setup, the profiler and tests; preserve them while internals remain package-owned. Housekeeping operation modules live under `world.housekeeping.demand` and `world.housekeeping.visits`, with `world.housekeeping_demand` / `world.housekeeping_visits` as thin re-export facades. Reception queue/task operations now live under `world.reception.service_queue`; the prior flat service entry points remain wrappers, and read-side owner/requester projections stay in `world.service_domains` / `world.api_projections`. Staff task offers and claims span all four services, so keep cross-domain mechanics in a separate staff-work operation owner rather than nesting them under one service or creating a generic hotel bus. Retain `world.staff_work` for shared definitions and schedule-fit policy and `world.staff_work_payloads` for payload construction. Any module move must leave the `world.services` facade and established `world.*` import/patch points intact until a separately reviewed compatibility migration proves they can be removed.

`world.services` remains the compatibility surface for existing callers. `advance_run` remains the owner of the Run lock, expected revision, RunRuntime lease/fencing checks, engine-result ordering and atomic persistence. `_apply_boundary` remains the owner of Run-before-Boundary lock order, current revision checks, saved-answer application, activity-history emission and atomic decision commit. Domain helpers may persist their existing operation rows and causal events only within the transaction boundary they have today; they must not create a new independently committed workflow or SimPy authority.

## Shared application-service foundation

The Run unit of work is integrated in `world.runtime.unit_of_work`; `world.services` retains the `world.run_unit_of_work` compatibility import and `_apply_boundary` enters that owner before locking the Boundary. The ordered boundary activity-history writer is `world.boundary_activity_history.record_boundary_activity_history`. This staff-work batch does not alter either mechanism or add a second context, transaction owner, generic bus, or history writer. Preserve explicit event-sequence and causal inputs, with all operation writes inside the caller's current transaction.

## Completed batch: room-visit request and cleaning transitions

Create `world.housekeeping_visits` for these existing operation helpers:

- `create_room_visit_request`, including `_record_room_visit_experience` and the empty-room/occupied-room arrival behavior;
- `_cleaning_window_open`;
- `_release_cleaning_task` and `_release_room_visit_task`;
- `_record_cleaning_window_skip`.

Keep the same names importable from `world.services` as compatibility bindings. Do not import `world.services` from the new module. Keep the public `world.services.create_room_visit_request` signature unchanged as a facade; pass the existing `OPEN_ACTIVITY_STATUSES` value into the internal operation so the new module does not depend on `services.py` or duplicate the status set. Preserve the operation's `transaction.atomic`, Run-first lock, requester/task/activity/occupant locks, validation errors, response rows, owner-scoped Evidence, Run revision update and return value. Its current production caller remains the `RoomVisitEventName.ARRIVED` branch in `advance_run`; service/API tests import the compatibility name. `_record_room_visit_experience` also serves `advance_run`'s persisted expired-visit outcome (around the deadline reconciliation at line 8199) and several `_apply_boundary` consent/refusal outcomes. Keep those existing service lookups resolving to the new writer without changing event order. The decision coordinator continues to choose event sequence, causal decision, event payload, retry owner and history projection.

Preserve exact event order and payloads for empty-room service start, `RoomVisitEventName.REQUESTED`, interruption of present occupants, closed-window `SKIPPED` plus optional `ActivityEventName.CANCELLED`, and refusal/key/consent/timeout handling. Preserve participant-only actors and Evidence, private responses, no inference from silence, one pending visit per task, cleaning-window half-open bounds, task cooldown/release and existing causal links. No model/schema/API changes, no new product semantics, and no broader task framework. This room-visit operation is integrated in PR #356; its transaction and event semantics remain unchanged.

## Completed operation batches: housekeeping and kitchen task demand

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

The kitchen operation moved `_ensure_meal_work` into `world.kitchen.task_demand.ensure_meal_work`, with the service facade injecting the existing adjacency, schedule and task-start-event lookups. The `advance_run` caller, lock, transaction, event ordering and task behavior remain unchanged. Housekeeping demand and visits now live under `world.housekeeping.{demand,visits}`, with the old flat modules retained as facades. These batches are integrated in PR #356; validation receipts are on the Session 2 owner card and in shared Git history.

## Completed reception queue and service-task batch

`_ensure_front_reception_service_task` and `_reception_request_has_open_slot` now live in `world.reception.service_queue` at shared candidate `eb196229`. `world.services` retains wrappers, injects `_eligible_staff_codes` at the prior lookup site, and keeps all callers unchanged. FIFO order, capacity, active-service counting, open-task statuses, event sequence/causality, task expiry and eligible-staff return values are preserved. Run transaction, lock and fence ownership remain with the existing coordinators. Existing focused reception tests and exact-head review cover this batch; see the Session 2 card and shared Git history for validation evidence.

## Completed reception request wait/leave choice

On exact base `2c4c7c1d69cca7ea61fe388060493ef881563abe`, `_apply_boundary` handles `ReceptionServiceWaitOption` by loading and locking the request, checking that the frozen owner/question/deadline/queue observation still matches, then recording WAIT_SELECTED or REQUEST_ABANDONED. LEAVE closes only the request attempt, expires its open reception task, cancels any active task activity, records owner-only experienced outcome evidence, flags the queue for refill, and supplies an activity-history cause. WAIT leaves request/task state unchanged and records its selection event. The existing `test_seeded_inquiry_reaches_queue_service_and_owner_delivery` exercises WAIT through the persisted boundary; `test_owner_can_leave_and_reenter_behind_a_new_queue_arrival` exercises LEAVE, queue refill and a later new FIFO entry. These are real caller-path tests, not module-placement checks.

A `world.reception.service_choices.apply_service_wait_choice` operation now owns request-specific validation and wait/abandon persistence. `world.services._apply_boundary` retains its caller-owned UoW, Run-before-Boundary locking, revision/fence checks and atomicity. The operation receives explicit inputs and returns coordinator effects; generic decision events, boundary status/revision, ordered history, queue task regeneration and retry-owner decision freezing stay in the coordinator. The adjacent inquiry travel activity and `advance_run` arrival/timeout/start/completion lifecycle remain unchanged. This batch was integrated at `ca841868d5f93c3268e4d820c3baf401fd3538dc`.

Preserve the exact request eligibility checks and error code, frozen-observation comparison, WAIT_SELECTED/REQUEST_ABANDONED payload and actor, causal event/decision, event ordering, owner-only Evidence, task reset fields, active activity cancellation, activity-history reason, queue refill timing, option payload and retry effects. Keep task expiration/cancellation request-specific; do not extract or alter shared staff eligibility/claim mechanics. Existing tests cover queue/wait/leave and reentry. Add only a behavior assertion if a relevant externally visible gap is confirmed, then prove it fails under the corresponding targeted mutation before restoring. No model/API/schema change or new product semantics.

## Shared-owner overlap and sequencing

- Session 3's `advance_run` precommit, no-future-work terminalization and snapshot-persistence extractions into `world/runtime/advance.py`, `world/runtime/advance_completion.py` and `world/runtime/advance_persistence.py` are integrated by the current base; the reception choice operation remains in `_apply_boundary`. Preserve this separation.
- Session 4's Run event-history projection batch is integrated by the current base in `world/api/projections/runs.py` and `world/history_views.py`; Session 2's wait/leave operation and its journey tests are integrated at `ca841868` and remain distinct. Leave serializer/projection files untouched.
- The integrated source has `world.reception.service_queue` and `world.reception.service_choices`; the service compatibility bindings remain. The delivered direct offer-choice module is `world.staff_work_offer_choices`; the current candidate is `world.staff_work_task_choices`. Keep `world.services._apply_boundary` as caller and compatibility entry point. Session 3's Run lifecycle/runtime work and Session 4's read projections remain distinct owners. If exact current source shows a transaction/lock, behavior, or test patch point cannot be preserved, narrow or defer the move rather than changing semantics.

## Delivered direct staff-task offer choice

The direct non-null-task `StaffTaskOfferOption` offer/accept/decline branch moved to `world.staff_work_offer_choices` in manager PR #356 at `c96dc00f`. The exact-base JIT and source reviews passed; focused persisted-boundary and wake/rollback tests passed 27/27 on owner base `ec4d7e1`. `_apply_boundary` retained the Run/Boundary transaction, lock, revision/fence, event/history, queue-refresh and decision-refreeze ownership. The service call-time `_interrupt_sleep_for_direct_offer` lookup is injected so its patch surface remains intact. The separate task-less category-offer and ordinary task-action branches remain in the coordinator at the current base.

## Delivered ordinary staff-task choice operation

Owner commit `d38acdc4969d81807aa017855f155d775be720f5` is integrated at shared head `8b9d8fe438132c721639fcc7c5f0a481bd0d29b0`. Concrete-task `StaffWorkOption` ACCEPT/RESUME/RELEASE/DEFER effects live in `world.staff_work_task_choices`. The exact-base plan and source reviews passed; 52 focused service/API tests passed on base `1b8d295d`, along with Django check, migration drift, Ruff, compileall and diff-check. The generated-option DEFER test has targeted mutation red/restore evidence. `_apply_boundary` retains category cleaning selection and stale no-eligible retry, Run/Boundary transaction/fencing, generic event/history and refresh/receipt ownership.

## Task-less category offer operation (integrated)

Integrated at shared commit `6e09ec4dee51e38591afb8b26733b178cddff4c9` in PR #356. The extracted module keeps the category-offer callback and current service collaborator lookup surfaces; plan/source reviews passed and focused tests plus targeted mutation evidence are recorded in the completing PR history.
## Validation and handoff

Category-offer outcome preservation is integrated in merged PR #356 and promoted to the parent sequence and ADR-specific contracts. It is a completed compatibility boundary; no further category-offer source work is selected by this workstream.

## Party meal decision application (integrated in PR #357)

The `PartyMealProposalOption`, `PartyMealResponseOption` and `PartyMealCancellationOption` branches from `_apply_boundary` are extracted to `world.restaurant.party_meal_choices` and integrated on main through PR #357 at `7e30c03e`. Existing behavior is covered in `world.test_party_meal_plans.PartyMealInvitationTests` and specified by ADR-0039/0041. The implementation preserves the existing boundary transaction, request order, generic event/history, sequence and revision ownership, with `_party_meal_proposal_context` injected from `world.services`. Its durable scope and outcome are promoted in the domain sequence; the child JIT is retired.

## Restaurant meal-wait application (integrated in PR #357)

The separate pre-service wait and post-opening seat-wait application validation is integrated in `world.restaurant.meal_wait_choices` on main through PR #357 at `7e30c03e`. It preserves ADR-0052's selected-opening wait and ADR-0031's distinct patience-based seat queue. Service callbacks, activity locks, Run transaction, generic event/history and activity persistence remain at their owners. The durable behavior contract is promoted here and in the ADRs; the child JIT is retired.

## Restaurant entrance information (integrated in PR #357)

The public entrance sign lifecycle is extracted in `world.restaurant.entrance_information` and integrated on main through PR #357 at `7e30c03e`. The module owns stable sign transition payload construction, the latest public sign query behind a `world.services` compatibility binding, and sign-specific read validation/event/Evidence creation. Event persistence, ordered sequence, causal source, Run/Boundary transaction, generic history, intention reset and retry ownership remain at the current coordinators. The existing explicit sign-read persisted-boundary test moved under `world.restaurant`; a stale frozen-sign test proves the selected-sign freshness check. Keep sign reading distinct from physical exposure and from any restaurant trip/order. Its child JIT is retired in PR #358.

## Housekeeping room-visit choice application (integrated in PR #357)

The housekeeping package owns durable visit creation, participant Evidence, cleaning-window skip and task release in `world.housekeeping.visits`. PR #357 also moved `RoomVisitAccessOption` and `RoomVisitResponseOption` application and the `touched_room_visits` post-decision resolution loop into that module. The legacy `world.housekeeping_visits` facade and `world.services` compatibility bindings remain. Request creation, arrival/deadline handling in `advance_run`, projections and option generation stay outside the slice.

Keep `_apply_boundary` as the Run/Boundary unit-of-work and ordered decision coordinator. The operation helpers retain the existing inner request/response row locks and domain writes, receive call-time callbacks for service compatibility lookups and return only the current coordinator effects (sequence, retry owner codes, touched visit codes, activity-history causes and payload/event details). Preserve ADR-0023's per-guest private response, non-consent semantics for ignore/silence, housekeeper-only occupancy observation, exact deadline rejection, unanimous-consent start, refusal/closed-window release, event/evidence causality and atomic rollback. Existing `StaffWorkOpportunityTests` cover these service/UoW paths, and fresh exact-diff review passed before integration. The durable source and acceptance map is promoted in the parent and domain sequence; the child JIT is retired in PR #358.

The workstream clears when a reviewed, validated operation batch and its exact commits are handed to the manager for consolidated integration, or when a concrete unresolved contract issue is identified with evidence and no safe scope remains.
