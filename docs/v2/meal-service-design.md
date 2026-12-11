# Calm-hotel meal service design

Status: implementation design for Stage 7a.3a, refreshed 11 December 2026 against v2 merge `9412aef`.

## Purpose

Replace the prototype's daily kitchen-preparation task with a small, observable live service loop. A person chooses to eat because hunger and their circumstances make it worthwhile. That choice creates demand; eligible cooks choose timed work to supply it; prepared food and seating determine when eating can happen. The engine carries time, access, queues, resource ownership, need effects and causal records. System One chooses among feasible options and must never make an unavailable meal appear available.

This is a calm-hotel feature. It does not introduce scarcity, a general inventory/economy, room service, infection, spoilage, recipes or arbitrary appetite rolls.

## Canonical service times and eligibility

The service windows are breakfast 07:00-10:00, lunch 12:00-14:00 and dinner 18:00-20:00. Use the existing shared meal-window definitions consumed by bootstrap and live scheduling; do not copy clock constants into rules or UI. Each window is half-open: it opens at its start and stops taking new meal requests at its end. A request accepted before close remains valid and can be cooked, served and completed after the window closes.

- A guest's restaurant meal option requires sufficient hunger under the existing pressure definition, an open service window, known/reachable restaurant access and an eligible first activity.
- An on-shift employee's meal option targets the staff room and is eligible only during that employee's typed break window. It cannot send a worker to the restaurant or interrupt current work. If the worker is already occupied with work, existing work eligibility rules continue to apply.
- Staff outside shift are outside this hotel simulation; bootstrap's pre-shift meal remains a separate seeded lead-up choice.
- Meal choices compete with other eligible pressure and duty choices in the same frozen decision. A window by itself does not create hunger, a meal request or a decision.
- Bootstrap remains Jev-free and seeded. Its meal events, timing, need effects and conditions must use the same window meaning as live service. Do not force a meal at handoff.

## Durable demand and production

MySQL remains the authoritative run state. Persist a typed meal request when a person selects an eligible meal choice, with run, owner, service location, service window, request time and stable sequence, lifecycle status, causal decision and event, and links to the activity that travels/waits/eats. A request belongs to one eater. Do not infer an order from merely having hunger, arriving at the restaurant or selecting a different activity.

Cook work uses the existing shared `StaffTask` lifecycle, reporting/offer rules and role eligibility. A typed meal-production batch groups a bounded set of oldest unserved requests and links them to one cook task. Batches are created only while demand exists and outstanding work is bounded by available on-shift cook capacity. The same order cannot be assigned twice; one batch cannot create more portions than linked orders. Preparation is timed work, not an instant side effect. On its committed completion, each linked request becomes ready and its eater can resume the persisted meal activity. Cooking, batch assignment, portion readiness, eating completion and hunger reduction have an inspectable causal chain.

Use explicit request and batch statuses with transitions validated at the transaction boundary. Keep meal wait reason distinct from seat/resource wait so a person or operator can tell whether food is being prepared or seating is occupied. Keep FIFO by request sequence when assigning an order to production and by existing persisted resource-request chronology when allocating seats. At the same simulation boundary, apply order creation, task availability, activity completion, and decision wakeups in declared domain order; stable IDs/sequences break ties. Provider latency must not affect simulation time.

Do not persist SimPy `Environment`, `Resource`, `Store`, or `Container` objects. Reconstruct resources from typed scenario capacities and durable order/activity state at every boundary, just as current activities are reconstructed. A `Resource` models concurrent seats/cooks; a `Container` is useful for homogeneous stock but would create a second inventory authority and is not required for demand-backed meals. Add an inventory abstraction only if a later feature introduces stock that exists independently of an order.

## Queue and capacity behavior in this slice

Retain the current typed location capacities as scenario data, including restaurant eating seats. Add a plausible staff-room eating capacity consistent with its footprint and occupant limit, documenting the provisional value. Measure the resulting backlog; do not claim it is calibrated. A person may wait in the meal activity until a requested portion and seat are both available. This is a mechanical, purposeful wait with a meal request behind it, not a generic Jev `wait` choice. For 7a.3a, people do not yet receive queue-length observations or choose to leave/return. If timed work or service cannot make progress, expose that as an explicit stuck state and fail the acceptance run rather than silently consuming hunger or fabricating food.

Meal order requests close at window end. Already accepted requests, claimed cooking tasks and ready portions continue to a terminal served/cancelled state. Do not cancel a task just because a service window closed. A provider refusal/deferral leaves the request uncreated. A later retry can only create a new request through a new eligible choice; it must not duplicate a saved decision's order.

## People, knowledge and history

In 7a.3a the cook knows the task's bounded order count and target service location, not the diners' private needs or unrelated histories. Diners know their own request and activity state. Do not expose hidden queue contents or coworker state in decision packets. A request or task being present is not evidence a diner observed a queue.

Record the order choice, batch/task creation, cook ownership/offer/decline, preparation start/completion, portion readiness, wait reason changes, eating completion and need effect as causal facts. Use actual participants and source-linked personal evidence only when delivery/participation semantics already support it. This slice does not add generalized bystander perception. Person inspection and run detail should distinguish requesting food, waiting on production, waiting on a seat, eating, and served; explain changes using linked decisions/events.

## Failure, interruption, restart and replay

All MealRequest, batch, StaffTask and Activity transitions that result from a boundary commit atomically with the boundary's world state and events. Never hold a database transaction around System One. After interruption or process restart, preserve request order, task ownership, remaining cooking/eating duration, resource chronology and already-saved choices; do not duplicate orders or portions. An interrupted cook task follows the existing shared task semantics and does not silently become a completed meal. Explicitly test cancellation/rescheduling and stale work if the batch or its order set changes.

Replay uses saved requests/answers and recorded mechanical outcomes; it must not make live provider calls or regenerate choices. Bootstrap randomness remains seeded and independent from live mechanics.

## Stage 7a.3a exit evidence

- Typed windows and eligibility match bootstrap and live time semantics, including exact open/close boundaries.
- Across scripted 100-person dinner, breakfast and lunch scenarios, guest and on-break staff demand can be chosen, served and completed. Multiple seeds show meaningful differences without forcing quotas.
- Production tasks exist only when orders need them, are bounded by on-shift cook capacity, can be accepted/deferred/declined under existing shared-task rules, and process orders FIFO without duplication.
- Cook duration, meal wait, seating contention, portions and hunger effects are separated and observable; no loop remains permanently blocked without an explicit failure in the run.
- Boundary/restart/replay coverage preserves immutable requests, task claims, timing, resource order and causes. UI inspection can explain representative order-to-outcome traces.
- A real local System One run includes at least one guest meal choice and one cook choice; report exact simulated endpoint, decisions, provider/fallback, wall-time and limitations. A progressing run gets enough wall time to reach this bounded target.
- Record queue length, number served, waits by reason, cook throughput, seat throughput, leftovers/unserved demand and relevant slow boundaries. Scripted engine evidence and real-provider evidence remain separate.

## Later work

7a.3b may add owner-specific queue/busyness observations and patience-shaped stay/leave/return decisions if 7a.3a produces queues worth deciding about. Room service remains a later paid convenience outside meal windows, with grounded knowledge and reason, displayed charge and delivery delay; no general cash economy is planned. Ingredients, water outage, batteries, spoilage and object degradation belong to future scarcity/outbreak work.
