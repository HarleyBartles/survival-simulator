# ADR-0031: Let diners choose whether to wait for a meal seat

- Status: Accepted, amended by [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md)
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md)

## Context

ADR-0029 made meal service durable and explicitly deferred queue perception and leave/return choices. The 7a.3a diagnostics show restaurant seats reached their configured capacity and food-preparation waits were measured in thousands of seconds; they do not establish how often or how long anyone waited for a seat. The current engine records a seat-wait reason when one occurs but does not let the owner choose whether to remain in a pre-order seat queue. People also must not gain omniscient access to the restaurant's other diners or kitchen state.

## Options considered

- Keep seat requests uninterruptible until a seat opens or the meal window closes. This is mechanically simple, but the person's patience, pressure and alternatives cannot affect the wait.
- Let a person cancel at any point, including after ordering. This would require semantics for in-flight preparation, partially prepared food, labor and seat release.
- Let the owner reconsider only while waiting for a seat, before an order exists. Preserve the committed order after seating and leave partial-food semantics for a later design.

## Decision

When a person joins a full seat queue, record the event and freeze a decision for that person only. Provide a count of people ahead only when the model treats them as observably queued; do not infer an expected wait from hidden queue state. Include the owner's own patience-derived wait deadline. Offer continued purposeful waiting alongside only currently eligible activities. If no meaningful alternative is eligible, continue the existing SimPy seat-resource request mechanically without a provider call. Passive changes in the queue do not wake other diners.

Selecting another activity interrupts the meal activity only when its typed wait reason is `seating`; cancel its temporary SimPy seat-resource request and persist the outcome with the decision. There is no durable meal order before seat claim. The wait timeout cancels the seat-resource request and wakes its owner. Record the owner-scoped experience as a timed-out interruption with the typed reason `meal_seat_patience_expired`, elapsed wait seconds and service window from the source event. This experience is included in the owner's later decision packet while it is relevant; it does not imply a meal order or hunger relief. At an exact tie, an already-granted seat wins over timeout; the existing meal-window or staff-break close phase still precedes seat assignment. On restart, reconstruct FIFO position and the patience deadline from durable activity request time and the owner's persisted profile.

Seat claim and order creation remain atomic. After that point, the meal is committed and runs through preparation and eating; this decision adds no post-order cancellation, refunds, partial-food disposal or inventory.

## Consequences

- Seat waiting becomes an explainable person-level choice while provider calls remain limited to meaningful decisions.
- Queue knowledge stays owner-scoped and does not reveal identities, private state or kitchen backlog.
- The 0..1 patience trait now has a typed, finite seat-wait effect that needs multi-seed sensitivity checks; its endpoints are not calibrated population claims.
- Later choices can distinguish a patience timeout from another interruption using source-linked owner experience; the engine does not ban a new meal attempt on that basis.
- The existing activity and meal-request records remain the source of truth; SimPy resource requests are reconstructed and cancellation must be idempotent.
- A later post-order departure policy must separately account for work already performed and food already in preparation.
