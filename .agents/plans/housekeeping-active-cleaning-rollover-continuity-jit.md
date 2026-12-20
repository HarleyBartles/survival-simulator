# Active housekeeping cleaning continuity across daily rollover

Status: JIT for a future bounded behavior change; plan-only goal.
Exact implementation source base: merged `main@5b5073f0bb10468a47caaa887c6f0dc1d7960b09`.
The earlier source comparison is consolidated below as design evidence, not a test result or behavior change.

## Accepted behavior

When the 06:00 daily housekeeping generation boundary is applied, a guest-room cleaning task that already has a claimed housekeeper and a linked `Activity` in `RUNNING` service stage is in progress. Preserve that task, its current owner and Activity through the rollover. Do not expire it as missed, cancel its Activity, or create/offer a competing task for that room at this generation. Its eventual `StaffWorkEventName.COMPLETED` counts as the room's cleaning for the day in which completion occurs. Do not create the room's next daily task before the following 06:00 generation window.

This is a housekeeping-only lifecycle rule. It does not borrow kitchen's per-order attempt, slot, timer takeover, burn or retry rules. A same-time service completion already applied at 06:00 is a completion on the new day; suppress a new room task in that same generation. A cleaning first entering service at the generation boundary is evaluated from its persisted state when the demand operation runs; do not infer an earlier start from travel or access-check state.

The Stage 6 roadmap records the ordinary replacement rule and this accepted future exception. The pause/release/failure and second-rollover semantics remain open and are not expanded by this plan.

## Housekeeping and kitchen recovery comparison

Housekeeping persists one room-targeted `StaffTask` and linked timed `Activity`, with visit request, private guest consent, deadline, completion and daily demand state. It has no per-cleaning attempt ledger. Kitchen persists distinct `MealPreparation` attempts linked to requests, cook task, slot, absolute due time and causal assignment; burn/retry and same-kitchen takeover are preparation-specific. In both domains, transient SimPy processes and queues are disposable projections rebuilt from committed SQL. The Run coordinator retains transaction, revision/fence, event sequence and command receipt. Kitchen has a committed preparation projection delivered idempotently after commit and conservatively invalidates on uncovered transitions. Housekeeping visit deadlines and running cleaning reconstruct from SQL; do not infer kitchen-style timer continuity or worker takeover. Preserve each domain's eligibility, consent, retry, interruption and outcome rules.

Current evidence includes `world/housekeeping/tests/test_demand_lifecycle.py` for daily replacement/idempotency, `world/housekeeping/tests/test_room_visit_lifecycle.py` for privacy, deadline, consent and reconstructed completion, and `world/test_services.py::MealServicePersistenceTests` for preparation burn/retry/takeover and warm/rebuilt runtime reconciliation. These source/test anchors show the current distinctions; they are not new test results. No common generic runtime abstraction is supported until another concrete domain pair demonstrates a shared responsibility.

## Exact-main source map

- `world.engine._engine_boundary_stream` selects the next housekeeping generation at 06:00 and appends `HousekeepingDemandEventName.GENERATION_DUE`. Its SimPy stream owns logical timing and transient Activity processes.
- The cleaning `work` process waits for the Activity's service duration. At its due time it marks the Activity complete, emits `StaffWorkEventName.COMPLETED` for the owned task, clears the runtime task owner and preserves the common boundary event order. A service Activity that was not due stays represented with its current stage/deadline.
- `world.services.advance_run` persists the engine result and Activity/task transitions under the existing Run transaction and event sequence before calling `_ensure_housekeeping_work`. It owns Run locking, revision/fence, causal event persistence and command receipt. Demand generation must use those persisted completion facts; it must not write around that transaction or directly update the warm runtime.
- `world.housekeeping.demand.ensure_housekeeping_work` currently requires the generation event at 06:00, checks current occupancy/use, uses the last room `StaffWorkEventName.COMPLETED` for clean-use history, expires all scheduled/available/offered/claimed/paused prior tasks, cancels pending visits and open linked Activities, emits `MISSED`, and creates the day's task. Occupied rooms currently receive a task even when cleaned earlier the same day. The new same-day completion rule therefore needs an explicit same-day completion check before ordinary occupied/used demand creates a duplicate.
- `world.runtime.snapshot.build_run_snapshot` serializes open Activities with activity status, stage, duration/remaining time, start/due time, route, person and task identity; it serializes the corresponding StaffTask status and owner. `world.runtime.lifecycle.create_run_runtime_from_sql` rebuilds from this SQL projection. No persisted SimPy process or additional runtime delivery message is needed for the accepted active path.
- `world.staff_work.task_choices.apply_staff_work_task_choice` owns staff pause, resume and release. Resume requires the paused task's current owner and an interrupted Activity. Generic release clears the owner and makes the task available while retaining an interrupted Activity; another worker's later acceptance is not a kitchen-style timer takeover contract. These paths are included only to identify unresolved rollover semantics.
- Existing focused precedent in `world.housekeeping.tests.test_demand_lifecycle.HousekeepingDemandLifecycleTests` covers daily replacement/idempotency; `world.housekeeping.tests.test_room_visit_lifecycle.HousekeepingRoomVisitLifecycleTests` covers pending-visit expiry and all-occupants-allow cleaning completion after reconstruction. Task pause/resume/release remains in `world.test_services.StaffWorkOpportunityTests`. Existing `world.test_services.MealServicePersistenceTests` establishes kitchen's separate preparation retry/takeover behavior.

## Bounded implementation scope for a future goal

Change only housekeeping's 06:00 demand decision and its focused service tests. At demand evaluation, preserve a same-room task if the claimed task has the same housekeeper as its linked `RUNNING` service-stage guest-room-cleaning Activity. Do not emit a missed-work replacement for that task. If a same-room `StaffWorkEventName.COMPLETED` with `task_code=guest_room_cleaning` is persisted in the current simulation day at or before this generation evaluation, do not create another task for that room in this daily window. On the following daily window, apply the existing occupancy/use rule normally.

Use existing task, Activity and completion-event facts; no schema field, second task owner, new event stream, engine-local rollover marker, kitchen-style attempt row, API change, generic runtime interface, or post-commit delivery is in scope. Keep event sequence, causal links, staffing eligibility, route/knowledge/access checks, work duration and person-owned choices unchanged. If the required same-day fact cannot be determined unambiguously from current committed events, stop and return a narrow design question rather than inventing a marker.

### Observable acceptance cases

1. **Active service crosses 06:00.** Build a claimed room-cleaning task and linked housekeeper Activity already running in service, with a due time after the 06:00 generation. Advance through the real `advance_run` boundary. Assert the same task identity and owner remain claimed, the same Activity remains running with its original `due_at` and remaining-time semantics, and there is no `MISSED`, `CANCELLED`, or second available task for the room. Assert the 06:00 boundary is applied once.
2. **Completion later on the new day.** Advance/reconstruct from committed SQL until that same Activity completes. Assert exactly one completion outcome on the new day, the same task becomes terminal, the housekeeper remains the completing actor, and no replacement task was created before the following 06:00 window.
3. **Completion exactly at 06:00.** Arrange the running cleaning Activity's persisted due time at the 06:00 boundary. Assert the engine completion is committed before housekeeping demand evaluation, counts as the new day's clean and suppresses a same-boundary replacement task. This specifically proves that service outcome ordering and task generation agree.
4. **Next daily window.** With the room still occupied (or with covered guest use since the completion), advance to the following day's generation. Assert the existing daily rule creates exactly one new room task at that window, not earlier, with no duplicate from the preserved task.
5. **Rebuild/replay safety.** Rebuild `EngineRuntime` from the committed 06:00 state before completion, then advance through completion. Assert the same Activity/task outcome and causal history occur once. Inject transaction rollback before commit and verify no rollover outcome persists; retry from reconstructed SQL and verify the boundary is applied once. Keep the existing invalidation/rebuild path; do not test or add warm-runtime delivery.

### Failure-first proof

Run the new real-service boundary test against unchanged exact main first and show it fails because the current generator expires/cancels the active task and creates replacement demand. After implementing the narrow guard, temporarily remove that guard and show the same test fails on task/owner/Activity/replacement assertions. For the exact-06:00 completion test, temporarily remove the same-day-completion suppression and show that it creates the unwanted new task. Restore every mutation and rerun the focused class. Do not add a test that merely asserts the new helper or source shape.

## Unresolved lifecycle choices - do not implement here

The accepted rule covers an active cleaning operation at one rollover and its eventual completion. It does not decide what happens if that carried work later pauses, is released/abandoned, or fails, or if it remains unfinished at a second 06:00 boundary. The existing replacement loop currently cancels open Activities and pending visits on daily replacement; silently preserving or reviving those states would expand the accepted change.

Options for a later product decision:

1. **One-rollover grace, then existing behavior.** Protect only a running service Activity at the first rollover. If it is paused/released/fails, apply the normal task lifecycle; if it is still unresolved at the next 06:00, expire/replace it. This is the smallest behavior change, but it can abandon a partially completed cleaning operation.
2. **Carry the same task until terminal resolution.** Retain the task and current owner through pause/resume and further daily boundaries; define explicit release/failure recovery separately. This avoids duplicate work but can keep an overdue obligation indefinitely and requires a policy for owner absence or unresolvable failure.
3. **Allow reissue after owner release/failure.** Keep completion credit with the new day, but make remaining work available to another eligible housekeeper through ordinary D1 choice, with a defined rule for the prior interrupted Activity (resume, cancel with event, or create a new Activity). This is a new work handoff contract and is not established by kitchen takeover semantics.

Recommendation for the current implementation slice: implement only the accepted active-at-rollover preservation and same-day completion suppression, and do not invent cross-worker resumption or failure retry. Before that source goal starts, ask the user to choose how a carried task that is paused/released/failed or survives to a second rollover is closed or reissued. If the user wants those states included in the first implementation, refresh this JIT with the concrete selected transition and tests.

## Architecture, exclusions and gates

Preserve ADR-0010 task ownership and personal choice, ADR-0022 Activity outcomes, ADR-0023 private consent/deadline state, ADR-0040 room-specific demand and deterministic eligibility, ADR-0053 one fenced RunRuntime/SQL recovery, and ADR-0058 domain-owned operations in one Run runtime. Keep exact simulation-time ordering, append-only causal events and restart/rebuild behavior. Do not treat process-local SimPy state as durable.

Plan-only gates: fresh exact-main source review of this JIT, design-question disposition for unresolved lifecycle semantics, and manager handoff. No source/test behavior change, DB/API setup, live Run, provider/model call, runtime delivery, migration, feature-map update or parent-plan edit is authorized by this goal. A separate implementation goal is required after the unresolved product scope is settled.
