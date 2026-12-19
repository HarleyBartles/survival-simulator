# ADR-0056: Keep meal-window duty until valid orders clear and keep cooking timers independent

- Status: Accepted
- Date: 2026-12-18
- Supersedes: None
- Amends: [ADR-0025](0025-recurring-staff-shift-schedules.md), [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md), [ADR-0034](0034-independent-meal-preparation-slots.md)

## Context

The restaurant sequence requires valid pre-close orders to finish even when assigned cooks cross a scheduled shift end. A cook may choose to hide or interrupt other activity while food is already cooking. The current preparation model pauses its timer with the activity and moves it with only its remaining time after a different cook accepts the released task. The SimPy timer also currently marks food ready without checking whether any cook can remove it from the cooking station.

The user chose that cooks rostered for a meal window remain eligible for new D1 task choices until that window's valid pre-close cooking queue clears. Other off-duty cooks can still volunteer. The user also chose that physical arrival at the cooking station at exactly the original finish second settles before food completion, while a D1 response applied at that boundary is too late.

This decision narrows the exception to demand-backed meal work. It does not establish overtime, a generic shift extension, ingredient stock, cooking quality, or a new resource-capacity model.

## Decision

### Meal-window duty and D1 ownership

For each kitchen task, persist the meal-window category and resolved absolute opening and closing times of its valid pre-close demand. The occurrence key is `(category, opening_at, closing_at)` in Run simulation seconds, so a later day's breakfast, lunch or dinner is a separate queue. A cook is rostered for that meal window when the cook's typed schedule is on duty at the occurrence's opening. While valid pending or preparing requests from that occurrence remain, rostered cooks remain eligible for meal-work D1 choices after their scheduled shift ends. This meal-specific eligibility is a duty commitment, not voluntary coverage. Cooks whose shifts begin after the opening receive ordinary eligibility while on shift, but no meal-duty extension after their shift ends. A qualified off-duty cook who is not rostered for the occurrence may accept only through the existing explicit voluntary-help choice.

The engine continues to decide eligibility, work fit, occurrence identity, task availability and ownership. For this slice, a cook is rostered to an occurrence when their typed schedule is on duty at that occurrence's opening. A cook whose shift begins later in the open window is not assigned rostered coverage for that occurrence, but may still choose to volunteer while off duty. Each new kitchen task still requires the worker's D1 choice. No task is accepted from a role title alone, no provider call is added for deterministic queue filling, and an off-duty volunteer does not count as scheduled coverage. Meal-window duty ends when no valid pending or preparing request for that occurrence remains. Ready portions awaiting diners do not keep kitchen duty open. Work for separate occurrences stays separate and FIFO order remains deterministic within each occurrence.

### Cooking timers, interruption and transfer

Each started order keeps its absolute persisted finish time through activity interruption and task ownership changes. An interruption does not stop or restart its timer. Hiding retains the task and slot claim but the interrupted cook is not attending the station. Only the task owner may choose RELEASE through D1. Releasing work clears ownership and frees the former cook's preparation slot while its active order timer continues.

An eligible cook already at the kitchen and with a free slot may choose the available task through D1 and take a running preparation into that slot. The task remains single-owner and the work has no travel reservation. Transfer changes the responsible slot but preserves the order's original `due_at`. `MealCookSlot.current_preparation` is authoritative live occupancy and current responsibility. `MealPreparation.slot` may retain its last assignment after no slot points back to that preparation; snapshot/API current cook and slot are null in that interval. On takeover, the successor slot points to the preparation and snapshot/API current owner changes to the successor, while assignment/release events preserve prior attribution. If the timer reaches its deadline before a successor takes responsibility, the food burns. The existing kitchen Location is the current model's sole cooking-station/hob zone. Station attendance requires that the responsible cook is physically there, owns the active kitchen task, has the preparation assigned to their slot, and has a running service-stage kitchen-preparation activity. Within-room coordinates remain outside this decision.

### Exact-time finish and spoilage

At a timestamp shared by a physical arrival and preparation finish, settle all movement arrivals and zero-time transitions into the kitchen service stage before checking preparation finishes. A cook arriving at the exact original finish second can therefore take the food off. A cook arriving later cannot. A D1 answer applied at the finish boundary follows the engine finish settlement and cannot retroactively prevent spoilage.

Without a responsible attending cook at settlement, emit one causal preparation-burn event, mark the current preparation attempt failed, free its slot, and return the same guest request to pending. The request retains its existing seat claim and does not reduce hunger. A later D1-accepted task may retry that same request. Preserve each attempt as a distinct `MealPreparation` row linked many-to-one to the same request, and preserve each burn/assignment in append-only WorldEvents. At most one attempt for a request may be PREPARING or PAUSED at once. A nullable unique active-request pointer and row-local status check enforce this: active statuses require `active_request IS NOT NULL` and `active_request = request`; terminal statuses require a null pointer. The explicit nonnull predicate prevents MySQL from accepting UNKNOWN for a null comparison. Run-locked transactions set/clear the pointer atomically with status; this uses the existing nullable-unique pattern for `RoomVisitRequest.active_task`. A direct database test must prove a PREPARING/PAUSED row with a null active pointer is rejected. No raw-food stock is consumed or introduced by this behavior.

SQL rows and events remain authoritative. SimPy timers are reconstructed from persisted absolute due times; every outcome and slot/task/request transition commits atomically under the single fenced Run owner. A committed finish or burn cannot be emitted again during rebuild, retry or replay.

## Alternatives considered

- Keep existing shift eligibility and timer-pausing rules. This would permit valid meal-window demand to remain unserved after the shift change and would allow interruption to extend cooking time, both contrary to the selected restaurant behavior.
- Pause timers, then transfer only the remaining time. This preserves the existing ADR-0034 contract but changes the original due time and fails to represent food continuing to cook while a person is absent.
- Keep food ready regardless of cook presence. This omits the assigned physical removal condition and cannot distinguish attended food from a spoiled attempt.
- Create a new order after spoilage. This would invent demand and lose the original guest's seat/order continuity; the selected model keeps the request outstanding.
- Add raw-food inventory and a SimPy Container. That introduces a second stock authority and broader economy semantics outside this slice; it remains a separate future decision.

## Consequences

- ADR-0025's remaining-shift fit rule has a meal-specific exception for valid kitchen work rostered to an exact service-window occurrence. Other work continues to obey its schedule and fit rules.
- ADR-0030's off-duty boundary gains a narrow meal-window duty commitment for cooks rostered to an active service window. Other off-duty staff remain volunteer-only.
- ADR-0029 and ADR-0034's preparation state, event, task packet, replay and API contract must carry enough information for service-window grouping, timer continuity, station attendance, takeover and failed-attempt recovery. A request may have multiple preparation attempts, but only one may be active; a new row preserves prior terminal attempts. Current owner/slot projection is nullable while the active preparation has no live slot, with historical responsibility retained in events. MySQL's unsupported conditional unique index is not used.
- Run bootstrap/ruleset identity must change when the new mechanics land. Runs pinned to the prior ruleset are not reinterpreted under this decision.
- The single kitchen node remains an intentionally coarse cooking-station model. A separate hob node, multiple hobs, ingredients, stock and in-room movement require their own current-main JIT if a later feature needs them.
- Mechanics tests establish deterministic contracts only. They do not calibrate meal duration, cook capacity, spoilage rates, natural acceptance, or staffing adequacy.

## Verification required for implementation

Behavior tests must prove timer continuity through hide and release, same-kitchen free-slot takeover without deadline reset, burn when no cook is attending, the user-approved arrival-first same-second tie, D1 lateness at the finish boundary, meal-window duty ending exactly when its valid cooking queue clears, voluntary coverage for other off-duty cooks, pre-close order validity, and SQL rebuild/replay without duplicate outcomes. Tests must fail when the timer reset or attendance/tie rule is mutated.
