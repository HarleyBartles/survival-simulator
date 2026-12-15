# JIT: Assign meal requests by durable cook-start event order

- Status: implementation active on exact base `main@76bd958461b341b002b3ff6d730055524d130959`. This refresh follows the merged characterization test in PR #196 and the Stage1 gate disposition in PR #232. Current main adds no `world/services.py`, `world/test_services.py`, or `world/engine.py` changes since the previous source audit; the current implementation still needs the event-order behavior below. The user-selected contract supersedes the earlier characterization-only disposition. This is a narrow Stage1 service behavior slice, not a claim about preserved Run2.
- Roadmap: Stage 1, restaurant seating and meal service.
- Owner scope: `world/services.py`, `world/test_services.py`, and this JIT. Update the Stage1 feature-map row only if the resulting behavior changes its recorded disposition. Do not edit unrelated Stage rows.
- Source pin: `main@76bd958461b341b002b3ff6d730055524d130959`.
- Preserved evidence boundary: Run2 ID2 was stopped before its next advance. Its saved state cannot establish whether a subsequent cook start assigned its pending orders. Do not open, query, resume, migrate, mutate or clean Run2 or its project/API/database, and do not claim this implementation characterizes or changes that historical outcome.

## Selected event-order contract

Use persisted `WorldEvent.sequence` as the durable total order for `ORDER_PLACED` and `PREPARATION_STARTED` events, including events at the same simulation time. Do not compare timestamps alone or infer ordering from ORM insertion phases after both event rows have already been persisted.

For each `StaffTask`, its first persisted `PREPARATION_STARTED` event establishes an immutable event-sequence cutoff for that task:

- A pending request whose causal `ORDER_PLACED` event sequence is lower than the task's start-event sequence is eligible for that task. The task may fill its available slots from those requests in FIFO request order, including further eligible requests as its slots free.
- A request whose `ORDER_PLACED` event sequence is higher than the task's start-event sequence is ineligible for that task for its remaining lifetime. It must remain pending for a distinct later eligible task whose start event follows the request event. Pausing, resuming, handover, or a newly free slot does not move the cutoff for an already-started task.
- At a same-time tie, the strict event sequence decides. A start event cannot claim an order later in the durable event sequence. Assignment remains atomic with the request, slot, preparation and causal links.
- If later-sequence pending demand is the only remaining demand after all requests eligible for a started task are terminal, that task must release its cook rather than remain open indefinitely. Normal demand-backed task creation can then offer a distinct later task when a cook is free. Do not change task ranking, staffing eligibility or meal-window timing.

No schema or migration is expected: both event kinds already persist in `WorldEvent` with a unique run-local sequence, and `MealRequest.causal_event` points to its `ORDER_PLACED` row. If source inspection demonstrates that the event sequence is not reliably allocated or persisted for a necessary path, stop and hand off the exact missing durability requirement before adding schema.

## Current behavior and gap

`advance_run` persists the engine's boundary events in event-list order, then persists all same-boundary `MealRequest` rows, then processes `PREPARATION_STARTED` rows. `_apply_meal_preparation_started` calls `_assign_meal_preparations`, which currently queries every pending request at that service location without comparing its causal event sequence with the task's start event. The later active-task/refill paths can also assign requests to an already-started task. Thus the ORM persistence phase order can make a later `ORDER_PLACED` row visible to an earlier start event's handler; durable event order must govern eligibility at every assignment path.

Existing coverage includes `test_new_cook_start_assigns_pending_orders_through_advance_run`, which proves the before-start case through the service path, plus direct assignment and later-order refill cases. It does not establish that a same-boundary request after one task's start remains pending for a distinct later-starting task. Preserve and adapt relevant coverage rather than duplicating a test whose assertions already prove the new contract.

## Acceptance test and source boundary

Add or extend a database-backed service-path case in `MealServicePersistenceTests`, using a configured restaurant inventory and valid active table claims. Preserve the positive path in which an order event persisted before cook/task A's `PREPARATION_STARTED` is assigned to A. Then, after that start boundary has been durably saved, have a seated diner create a new order through a second ordinary `advance_run` while simulation time remains unchanged. This is a later durable event at the same simulation timestamp, not a synthetic call to the assignment helper. Assert `PREPARATION_STARTED(A).sequence < ORDER_PLACED(late).sequence`, the late request remains `PENDING`, and no preparation/slot/assignment event links it to A. When a free cook is available, assert demand-backed work creates a distinct later task for the still-pending request.

Also cover a late request at a later simulation time while A has an open slot, then completion of A's pre-start preparation. Assert the later request never fills A's slot, remains pending, and does not prevent A from releasing after all requests eligible under A's immutable cutoff are terminal. A later distinct task may become available for the pending request. Verify the actual service path, FIFO among eligible requests, task ownership, distinct slot occupancy, exactly-once preparations and assignment/start events, persisted statuses, event sequence/time, and causal links to each order and accepting decision. Direct `_assign_meal_preparations` calls alone are insufficient.

Keep changes within `world/services.py` and `world/test_services.py`, plus this JIT. Expected service seams are `_assign_meal_preparations`, `_apply_meal_preparation_started`, `_apply_meal_preparation_boundary`, the active-task assignment pass in `advance_run`, and `_ensure_meal_work`'s coverage accounting. Apply the same immutable first-start-event cutoff to every production path that assigns pending orders or retains a started task based on pending demand. Direct helper tests may explicitly supply a start event or remain focused on helper mechanics; they must not imply a started task may accept later-sequence orders.

## Red/green and validation

1. Verify the exact base, current source, feature-map/roadmap row and simulation invariants before edits. Establish the isolated implementation worktree's identity before any database setup. Do not reuse any application or Run database.
2. Add the service-path acceptance test first and run it against the unmodified service code. Its intended failure must show a request with S_L > S_A was assigned to A (or the later demand was otherwise not retained for B), not a fixture/setup failure. Capture only the concise test outcome in the handoff; do not commit a test-result receipt.
3. Implement the smallest service fix that enforces the immutable event-sequence cutoff across initial assignment, same-boundary assignment, later refill and task completion/release. Preserve FIFO within each task's eligible request set, existing causal event/decision links, current task ranking and physical table claims. If meeting the contract requires a schema migration, changed engine event production, changed meal/service timing, or edits outside the owned files, stop and report the exact dependency rather than expanding scope.
4. Run the new service test and directly affected `MealServicePersistenceTests` through the standard Django runner and the implementation worktree's own identity-checked disposable MySQL test database. Do not use an API, real run, external provider, hosted inference, or Run2 database. Run the repository's existing focused gate only; do not add unrelated tests.
5. Prove the negative behavior with a behavior-specific mutation: remove/invert the start-event sequence cutoff so a later-sequence request becomes eligible for task A; the test must fail specifically on assignment to A / failure to remain pending for B. Restore the implementation and rerun the focused tests. If the mutation fails for an unrelated reason, correct the proof and repeat.
6. After the final diff is frozen, obtain a fresh independent GPT-6 Luna/medium exact-head review. Fix findings and repeat exact-head review until PASS. Run `git diff --check`, verify the final base/head and changed paths, open one draft PR, and report the exact plan/source hashes, test and mutation outcomes, review disposition, and resource closeout.

## Stop, cleanup and historical limits

- Stop and report a precise blocker if the required event order cannot be produced through the normal engine/service path, the table/order fixture cannot preserve real claims, or a source change outside the authorized service/test files is required.
- Preserve compatibility with unrelated event and meal behavior. Do not weaken causal, FIFO, inventory, close-window, or request/claim invariants to make the test pass.
- Keep Run2 ID2 untouched. The test establishes the selected current event-order contract only; it cannot retroactively establish the unobserved outcome of Run2's next boundary or alter its evidence.
- If a disposable test project/volume is needed, identify its exact Compose project, container, database and port before use. After validation and review, remove only that exact helper project and volume using the documented worktree cleanup command, then verify those exact identities are absent. Do not use broad Docker pruning or clean another owner's resources.
