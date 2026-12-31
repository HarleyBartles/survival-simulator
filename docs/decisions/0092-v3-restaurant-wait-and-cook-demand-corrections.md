# ADR-0092: Preserve diner choice at restaurant wait expiry and reconcile cook demand

- Status: Accepted
- Date: 2026-12-31
- Amends: [ADR-0028](0028-purposeful-pressure-deferral-for-singleton-choices.md), [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md), [ADR-0056](0056-meal-window-duty-and-cooking-takeover.md), and [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md)

## Context

Run 26 showed three guests choose a ten-minute table wait, then return to their rooms automatically at expiry. They could immediately consider breakfast again and repeat the journey. A wait option disclosed its length but not the automatic return. A separate dinner path offered off-duty cooks their own seated orders as kitchen work; when a cook accepted, the person moved to the kitchen, the order stayed `SEATED`, and a later return-arrival check could still report actionable demand from a stale related-object snapshot. Run 26 also froze a four-hour hunger deferral described as a “short interval.”

## Decision

At table-wait expiry, if the saved meal service remains open and no seat became available, the diner receives one fresh choice to continue waiting for another ten minutes or leave for their saved feasible return location. Continuing preserves their original FIFO arrival position and renews the patience deadline. Leaving starts a durable return journey and ends that order as `LEFT` when the diner arrives. Service close still closes unseated orders before table allocation and does not offer continued waiting after service has closed.

The initial wait choice states that after ten minutes without a seat, the diner will choose whether to continue or return. The expiry choice explains that the wait ended and names the current service window's saved closing time. The owner decides; no automatic return or repeated boundary prompt occurs.

A cook's own seated restaurant order is not kitchen work offered to that cook. Other qualified cooks may still prepare it. A staff member with an active restaurant meal journey cannot accept kitchen work, and a previously frozen offer is revalidated at acceptance so a newly started meal remains intact and the work offer becomes unavailable. This does not add a meal interruption choice or force a diner to finish or abandon eating. If accepted return travel reaches the kitchen after the diner has left the restaurant, the engine clears the stale table, marks the order `LEFT`, records `demand_gone`, and reports no actionable task. Existing route, role, duty, order and idempotency revalidation remains authoritative.

Pressure-deferral reasons derive their readable duration from the exact persisted `review_interval_seconds`. A packet does not call a multi-hour delay short or give a reason inconsistent with its saved review boundary.

## Consequences

- Restaurant wait expiry remains a durable personal choice with worker-restart reconstruction and ordinary command idempotency.
- FIFO order is preserved for a diner who explicitly continues the same wait.
- Meal service defaults, close-before-seating, active meal completion, meal effects, and staff meal interruption behavior do not change.
- Staff work does not overlap an active personal restaurant meal; resolving what to do with an interrupted meal remains future product design.
- No preference or frequency claim follows from Run 26's one-seed choices.
