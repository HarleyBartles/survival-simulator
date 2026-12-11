# ADR-0029: Persist meal demand and batch work as run state

- Status: Accepted
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0003](0003-record-runs-for-replay-and-intervention.md), [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0022](0022-record-engine-owned-activity-outcomes.md), [ADR-0025](0025-recurring-staff-shift-schedules.md)

## Context

The calm hotel needs live meal service. A person's pressure-grounded choice creates demand; cooks choose time-bounded work to supply it. Existing activity and resource state is reconstructed through SimPy at each database boundary. Persistent meal stock held only in a SimPy `Container` would be lost across reconstruction unless duplicated into a second source of truth. Treating a meal activity as complete before food is ready would also grant hunger relief without service.

The simulation must preserve owner-scoped requests, FIFO order, task ownership, service capacity, causality, replay and restart. This does not yet need ingredients, stock independent of demand, cash, room service or food spoilage.

## Options considered

- Keep all meal requests, supply and queues inside SimPy resources. This aligns with simulation process APIs but does not survive the current reconstructed-environment boundary without separately persisting and rebuilding queue ownership and chronology.
- Produce scheduled meals into a durable general inventory. This provides stock for future scenarios but introduces inventory ownership, replenishment, consumption and spoilage semantics that the calm hotel does not yet need.
- Use only the existing generic `eat` activity and assume food is available. This preserves current mechanics but cannot explain demand, cooking work, shortages, preparation duration or a meal-service queue.
- Persist typed meal requests and bounded production batches in MySQL, link each batch to shared cook work, and let the engine use SimPy for timed preparation, travel, seating and eating. This keeps durable facts authoritative and makes portions demand-backed, but adds domain records and requires atomic batch/order transitions.

## Decision

Represent each accepted meal choice as a durable, owner-scoped meal request. Group a bounded number of FIFO requests into a durable meal-production batch linked to the existing shared `StaffTask` lifecycle. Cooks choose available eligible work; the engine determines timing and service feasibility. A completed batch makes exactly its associated requested portions ready. A meal activity does not reduce hunger until its eating duration completes after the portion and seat are available.

MySQL records requests, batch/order membership, staff-task ownership, activity state, resource-request chronology and causal events atomically at existing boundaries. SimPy environments and resources remain disposable reconstructions from this persisted state. Use SimPy `Resource` for concurrent capacity such as cooks and seats. Do not add `Container` as a second portion authority while portions exist only to meet recorded demand; introduce durable stock only when a later feature needs it.

Use shared typed definitions for the breakfast, lunch and dinner windows and align bootstrap with the same window semantics. Guests use the restaurant during windows. On-shift staff use the staff room only during their individual break windows. Open windows allow grounded choices but do not force people to eat. Accepted requests continue after close. Cook work is bounded by active staff capacity; assigning, preparing and serving orders uses stable FIFO chronology.

The first implementation excludes queue-length perception and leave/return decisions. It records the durable waiting reason (food preparation versus seat capacity) so a later slice can decide whether observed queues create meaningful choices. It also excludes room service, payment, ingredients, spoilage and any general economy.

## Consequences

- Meal demand, production, service and recovery become inspectable persistent run state rather than transient SimPy state.
- Every order and portion has an owner, service location, window, stable chronology and causal path to the decision and cook work that produced it.
- Request creation, batch assignment and completion effects must be idempotent and transactionally consistent; restart and replay must not duplicate orders or portions.
- SimPy remains the timing/concurrency mechanism, while the database remains the authority across boundaries. Resource instances are reconstructed, not persisted.
- Queue behavior and the adequacy of initial cook/seat capacity remain measured scenario assumptions; they are not calibrated by this decision.
- Later inventory, room service, service-window exceptions or generalized queue choices require separate design and may amend this record.
