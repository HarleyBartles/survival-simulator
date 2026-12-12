# ADR-0032: Assign meal batches after cook acceptance

- Status: Amended by [ADR-0034](0034-independent-meal-preparation-slots.md); typed service-location and cook-ownership decisions remain active
- Date: 2026-12-11
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md)

## Context

ADR-0029 currently creates a durable batch and assigns FIFO meal requests before a cook owns the associated task. The 7a.3c evaluation needs to compare cook-specific batch capacity. A task created before ownership cannot truthfully carry that capacity: the task may be accepted by any eligible cook or remain unclaimed. Meal requests also serve more than one location (the restaurant and staff room), while every cook task targets the kitchen. A durable assignment therefore needs both an actual owner and the task's service location.

The current boundary applies answered decisions atomically in stable person order. Both direct cook acceptance and supervisor-offer acceptance can successfully assign a task. Assignment must remain consistent across both paths, same-boundary conflicts, restart and replay. The existing meal request is durable demand; the batch is a record of demand claimed by a particular cook task.

## Options considered

- Keep creating batches before acceptance and attach whichever cook later claims them. This preserves current behavior, but capacity is not actually determined by the cook who owns the work.
- Recover the service location later from event JSON or scan historical events. This avoids a column but makes current task identity depend on event-chain traversal and payload conventions.
- Persist a nullable meal service-location reference on kitchen tasks and create the batch only after successful ownership. This adds one typed field to the shared task model but keeps location and ownership explicit and queryable.

## Decision

For kitchen-preparation tasks, persist the meal service location separately from the task's kitchen target. Other task kinds leave this field empty. Pending, unbatched requests create bounded demand-backed task opportunities, not batches or order claims. When a cook successfully takes ownership, the same atomic decision boundary claims the oldest still-pending requests for that task's service location up to the active batch cap and creates the durable `MealBatch`. Use one shared helper after the successful owner claim in both the direct `StaffWorkOption` and supervisor-offer acceptance paths.

An unclaimed task has no batch and owns no requests. If another same-boundary claim has consumed the demand before this task is applied, reject this task as unavailable and reconcile it as expired; do not create empty cook work or a zero-portion batch. Apply claims in the existing deterministic decision order and preserve FIFO `(sequence, id)`. Batch creation, request links, causal events and task ownership commit or roll back together. An accepted task and its batch retain the selected cook's capacity basis and exact membership for restart and replay; do not recompute historical membership from a later profile or policy.

This changes only the durable meal-task ownership boundary. It does not adopt cooking skill, change the fixed-four production default, alter task duration, meal windows, seating, stock, ingredients or other task lifecycles. Those candidate policies remain subject to the 7a.3c matched evaluation.

## Consequences

- A meal batch has an actual cook owner at the time its orders are claimed, making cook-specific capacity measurable and causal.
- Restaurant and staff-room demand remain independently addressable although both tasks target the kitchen.
- Decision application gains one meal-specific atomic transition and a nullable field on the shared staff-task model; non-meal task lifecycles remain unchanged.
- Empty or stale tasks can arise from same-boundary competition and must be resolved without duplicate claims or stranded orders.
- Fixed-four parity with the pre-assignment flow must be established before comparing any skill-derived policy.
- Existing historical runs are disposable for local iteration; production/replay records created under the new schema must preserve exact batch membership.
