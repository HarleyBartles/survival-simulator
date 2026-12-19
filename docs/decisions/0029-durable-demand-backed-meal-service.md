# ADR-0029: Persist meal demand and production work as run state

- Status: Accepted, amended by [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0032](0032-assign-meal-batches-after-cook-acceptance.md), [ADR-0034](0034-independent-meal-preparation-slots.md), [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md), [ADR-0053](0053-run-owned-simpy-runtime.md) and [ADR-0055](0055-meal-window-duty-and-cooking-takeover.md)
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md), [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0022](0022-record-engine-owned-activity-outcomes.md), [ADR-0025](0025-recurring-staff-shift-schedules.md)

## Context

The calm hotel needs live meal service. A person's pressure-grounded choice creates demand; cooks choose time-bounded work to supply it. Existing activity and resource state is reconstructed from SQL through SimPy at each database boundary. For the accepted Run-owned lifecycle in [ADR-0053](0053-run-owned-simpy-runtime.md), one fenced owner may retain a process-local environment between committed boundaries, but SQL remains authoritative and the environment is rebuilt after restart, ownership/revision change, or decision application. Persistent meal stock held only in a SimPy `Container` would be lost on rebuild unless duplicated into a second source of truth. Treating a meal activity as complete before food is ready would also grant hunger relief without service.

The simulation must preserve owner-scoped requests, FIFO order, task ownership, service capacity, causality, replay and restart. This does not yet need ingredients, stock independent of demand, cash, room service or food spoilage.

## Options considered

- Keep all meal requests, supply and queues inside SimPy resources. This aligns with simulation process APIs but does not survive the current reconstructed-environment boundary without separately persisting and rebuilding queue ownership and chronology.
- Produce scheduled meals into a durable general inventory. This provides stock for future scenarios but introduces inventory ownership, replenishment, consumption and spoilage semantics that the calm hotel does not yet need.
- Use only the existing generic `eat` activity and assume food is available. This preserves current mechanics but cannot explain demand, cooking work, shortages, preparation duration or a meal-service queue.
- Persist typed meal requests and bounded production batches in MySQL, link each batch to shared cook work, and let the engine use SimPy for timed preparation, travel, seating and eating. This keeps durable facts authoritative and makes portions demand-backed, but adds domain records and requires atomic batch/order transitions.

## Decision

Represent each meal choice as travel toward service, not as an order. At service, atomically claim a seat and create the durable owner-scoped meal request at the same simulation boundary. A person travelling or waiting for a seat has no order and creates no cook task or portion. A diner holds the seat through preparation and eating; release it only when eating completes, and release restaurant occupancy on actual departure. At the exact half-open service-window end, close precedes seat assignment: unseated diners fail the activity and decide again, while seated orders continue after close. Group a bounded number of FIFO requests into a durable meal-production batch linked to the existing shared `StaffTask` lifecycle. Cooks choose available eligible work; the engine determines timing and service feasibility. A completed batch makes exactly its associated requested portions ready. A meal activity does not reduce hunger until its eating duration completes after the portion is ready.

MySQL records requests, batch/order membership, staff-task ownership, activity state, resource-request chronology and causal events atomically at existing boundaries. SimPy environments and resources are reconstructed from this persisted state when a Run runtime is created or invalidated; a current fenced owner may reuse them between atomic boundary commits under ADR-0053. Use SimPy `Resource` for concrete scarce capacity such as cooks and seats. Activity definitions must name the resource they require; missing or nonpositive required capacity is a scenario configuration error, never an implicit capacity of one. Do not create a shared reading resource unless the scenario models a scarce shared object. Track room occupancy separately from seats and other facility capacity. Do not add `Container` as a second portion authority while portions exist only to meet recorded demand; introduce durable stock only when a later feature needs it.

The kitchen does not receive a recurring scheduled task. Create a shared cook task only for unassigned pending requests, group requests in FIFO batches up to the typed portion cap, and limit outstanding batches to free eligible cooks who are actively on shift. A scheduled break is not active duty capacity. If no cook is available, preserve pending demand until a later shift, the end of a break, or released capacity. Wake the affected worker when their break closes so existing work is reconsidered, even when the batch was created earlier. If the worker is in interruptible leisure, freeze the due task choice with its normal interruption context rather than dropping the wake at the open-activity filter. A task acceptance is not cooking: mark its batch as preparing only when the SimPy activity reaches the kitchen service stage. Pause and resume preserve the same batch and linked requests. A task that expires before preparation releases its still-pending requests for a later batch.

Use shared typed definitions for the breakfast, lunch and dinner windows and align bootstrap with the same window semantics. Guests use the restaurant during windows. On-shift staff use the staff room only during their individual break windows. Open windows allow grounded choices but do not force people to eat. Accepted requests continue after close. Cook work is bounded by active staff capacity; assigning, preparing and serving orders uses stable FIFO chronology.

The first implementation excludes queue-length perception and leave/return decisions. It records the durable waiting reason (food preparation versus seat capacity) so a later slice can model person-specific observations and choices. ADR-0031 amends this boundary for pre-order seat waiting: the seat owner may reconsider before order creation, while a seated order remains committed through preparation and eating. It also excludes room service, payment, ingredients, spoilage and any general economy.

## Consequences

- Meal demand, production, service and recovery become inspectable persistent run state rather than transient SimPy state.
- Every order and portion has an owner, service location, window, stable chronology and causal path to the decision and cook work that produced it.
- Request creation, batch assignment and completion effects must be idempotent and transactionally consistent; restart and replay must not duplicate orders or portions.
- SimPy remains the timing/concurrency mechanism, while the database remains the authority across boundaries. Resource instances are never persisted and are rebuilt from SQL on runtime creation/invalidation; reuse between committed boundaries is permitted only under ADR-0053's single-owner fencing and reconstruction contract.
- Queue behavior and the adequacy of initial cook/seat capacity remain measured scenario assumptions; they are not calibrated by this decision.
- Later inventory, room service, service-window exceptions or post-order cancellation require separate design and may amend this record. Pre-order person-specific seat waiting is specified in [ADR-0031](0031-purposeful-meal-seat-waiting.md).
