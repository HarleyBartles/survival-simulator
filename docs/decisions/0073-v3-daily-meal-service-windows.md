# ADR-0073: Add versioned daily meal service windows to v3

- Status: Accepted
- Date: 2026-12-23
- Amended by: [ADR-0086](0086-v3-guest-meal-opportunities.md) and [ADR-0088](0088-v3-staff-pre-hunger-meal-opportunities.md)
- Supersedes: None
- Amends: [ADR-0029](0029-durable-demand-backed-meal-service.md), [ADR-0031](0031-purposeful-meal-seat-waiting.md), [ADR-0043](0043-per-run-schedules-and-observation-windows.md), [ADR-0052](0052-schedule-aware-pre-service-meal-wait.md), [ADR-0061](0061-narrated-v3-decisions.md), and [ADR-0071](0071-v3-scheduled-guest-arrival-and-check-in.md)

## Context

The first-hotel v3 contract currently serves one standard meal all day. The user has chosen three daily service windows for new first-hotel Runs while retaining the single standard meal. This changes when the existing meal journey is available; it does not add food variants, menus, stock, or cook-skill behavior. The change must preserve the meaning of existing v3 Runs and maintain person agency, owner-scoped knowledge, durable ordering, and recovery.

## Options considered

- Keep the continuous service window. This preserves current v3 behavior but does not provide the requested breakfast, lunch, and dinner periods.
- Reinterpret all existing first-hotel Runs with daily windows. This changes saved Run behavior and historical choice meaning when code defaults change.
- Add immutable definition-5 semantics with saved daily windows, preserving earlier definitions. This makes the change reproducible and lets the existing journey carry the added schedule boundaries.

## Decision

New first-hotel definition-5 Runs use one standard meal during daily half-open service windows: breakfast 07:00-09:00, lunch 12:00-14:00, and dinner 18:00-22:00, in simulation-local seconds. These are scenario defaults, not calibrated or realistic hotel rates. Existing definition-3 and definition-4 Runs retain their saved all-day meal behavior, and no historical Run or event is rewritten.

Hunger continues to grow with each person's persisted v3 profile across open and closed periods. Crossing personal tolerance creates a person-owned choice; it never forces a meal. During an open window, the existing standard meal remains an eligible choice. When service is closed, a person may choose a distinct durable travel-and-wait activity only when the person knows the saved schedule and the next opening is at most 60 simulated minutes away at choice time. They may choose an eligible alternative, including hunger deferral. Travel reaches the restaurant before waiting for an opening; when service is already open at arrival, the wait completes on arrival. Completion yields a fresh owner choice and does not create an order, seat claim, preparation, served event, or hunger relief. The existing FIFO seat wait remains a separate pre-order choice after service opens.

At the exact half-open close boundary, close precedes seat assignment. A person who is travelling or still waiting for a seat has no seated meal request; the durable travel/order-intent row is closed with one owner-scoped `v3.restaurant.meal_closed_before_seating` event linked to the originating choice. A diner already in the restaurant but still unseated begins durable return travel to their saved room or work location and receives a fresh choice after arriving. A diner still travelling to the restaurant stays at their saved origin and can reconsider there. A seated diner has a committed order; preparation and eating finish through the existing durable order lifecycle after close. The window boundary does not cancel accepted work or silently force another meal order. Stable same-time ordering uses this close-before-seat rule, then the existing queue and capacity order. A meal choice made while open whose travel reaches the restaurant at or after close follows the same rule. A seat freed at exact close cannot be claimed by a queued diner.

Definition-5 Runs persist the three resolved windows in their versioned `v3_configuration`. The legacy `Run.schedule` contract retains its distinct window durations and validation so v2 schedule meaning is not silently changed. Existing checked-in guests receive owner-scoped initial Evidence at Run start that the standard-meal schedule is 07:00-09:00, 12:00-14:00, and 18:00-22:00; this is a declared initial condition, not a fabricated in-simulation communication. A guest arriving later learns those same schedule facts only through completed check-in communication. The receptionist receives owner-scoped scenario Evidence for the same schedule and may communicate those facts during completed check-in. Other guests' private state is never part of the message. Known schedule facts are passed to a person's Qwen narration only when relevant to that person's current situation or already eligible meal choice. No prompt receives hidden live state or all-person knowledge. Engine eligibility and outcomes remain authoritative.

The windows govern guest and staff standard-meal eligibility at the restaurant. Cook work remains demand-backed. New work is created only for valid seated orders; cooking and seated orders already accepted continue through close under the existing task, timer, capacity, and takeover contracts. Job title or an open window alone does not force staff work. The implementation remains limited to the individual meal journey and does not infer parties or relationships from arrival, occupancy, or simultaneous choices.

## Consequences

- New Run manifests identify definition 5 and preserve its resolved service windows for replay; definitions 3 and 4 continue under their saved behavior and legacy `Run.schedule` remains unchanged.
- Closed-window hunger choices can expose a known upcoming opening without creating premature meal demand or resource claims.
- Check-in becomes an explicit schedule-knowledge boundary in addition to communicating the assigned room; initial in-house knowledge remains distinct from an event.
- Close timing, seat queue ordering, cook task creation, prep completion, eating, and recovery must share one durable ordering contract and be covered at exact boundaries.
- The initial hours are product defaults, not calibration evidence. Changing them later requires new Run inputs or a new scenario definition and cannot reinterpret saved Runs.
- Parties, menu variety, stock, spoilage, room service, cooking skill, and broad communication remain outside this decision.
