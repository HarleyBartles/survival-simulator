# ADR-0025: Represent recurring staff shifts as typed schedules

- Status: Accepted, amended by [ADR-0056](0056-meal-window-duty-and-cooking-takeover.md)
- Date: 2026-12-10
- Supersedes: None
- Amends: [ADR-0015](0015-explicit-staff-reporting-and-role-work.md)

## Context

The hotel has a fixed staff roster with duties and person-specific needs. Duty must be meaningful at the time work is offered, while staff still choose whether to pursue available work or a justified personal activity. The initial calm-hotel model needs continuous coverage for reception, security and meal preparation across breakfast, lunch, dinner and overnight without turning each shift into an activity or running a clock poll for every person each second.

## Options considered

- Treat every staff member as always on duty. This avoids schedule state but allows work to be offered at any hour and makes breaks indistinguishable from random leisure.
- Represent each shift as an activity or staff task. This reuses existing lifecycle mechanics but conflates scheduled duty with active work, creates unnecessary ownership and interruption semantics, and makes shift state look like a chosen task.
- Store a typed recurring schedule assignment per staff member and derive duty and break availability from logical time. Record transitions as causal events and evaluate options only when relevant boundaries occur. This keeps the schedule stable and replayable, but adds schedule definitions, transition boundaries and owner-specific packet fields.
- Generate unconstrained individual shift rotations from the seed. This adds variation but risks breaking role coverage and would require every generated schedule to be persisted as run history.

## Decision

Represent each staff member's recurring schedule with a typed schedule assignment that identifies both their shift and their individual break window. Duty and break availability derive from that assignment and simulation time; immutable transition events record when those facts change. Persist the schedule code with the person so restart and replay recover the same assignment. Do not create one running activity per employee or poll schedules at fixed sub-second intervals.

The first hotel schedule has two 12-hour shifts: day 06:00-18:00 and overnight 18:00-06:00. The scenario assigns staff to shifts explicitly to cover meal-service periods and essential roles. This rota and its initial staggered break windows are fixed scenario data; seeded variation remains in people's profiles, histories and bootstrap choices. Break windows are person-specific, scheduled opportunities. They do not automatically interrupt work or compel an activity; only already-eligible personal activities may be selected during a break window.

The seeded no-Jev bootstrap spans the schedule around the 18:00 live handoff. At its 00:00 start, the overnight roster is already on duty in the hotel from the shift that began the prior evening. It hands over at 06:00 and returns off-site. When the 16:00 storm begins, off-site overnight workers return for shelter and arrive wet before their next shift begins at 18:00. Each rain exposure is causally linked to the storm; its preceding off-site presence remains a separate provenance reference. Overnight hydration is offered only when its full duration fits before the 06:00 shift handoff. Day staff work from 06:00 through their 18:00 shift end but cannot leave the hotel after the storm. Guests likewise have seeded overnight stays, day routines and off-site arrivals; any person remaining outside during the storm is exposed to rain and must reach the hotel by cutover.

Staff work options require the decision owner to be on shift and the task to fit within the remaining scheduled period. Work already in progress is not forcibly interrupted by a shift or break transition. A worker's own schedule may appear in their decision context and operator inspection; another worker's live schedule is not sent as hidden coworker context.

## Consequences

Shift assignment becomes run state and part of the person-specific decision contract. Bootstrap, boundary selection, work eligibility, replay, inspection and tests must agree on one typed schedule definition. The engine has additional work boundaries at shift and break transitions, but does not wake unrelated people or add continuous polling. Bootstrap uses seeded fast-forward routines and persists the generated transitions and outcomes so the live start state is both varied and reproducible. The first rota is deliberately small; changing the number or length of shifts, role assignments or coverage rules requires measured service evidence and an updated decision.

This decision does not define meal stock, kitchen capacity, meal-request queues, room service, pay, overtime policy or a general workforce scheduler. Those are separate roadmap decisions and remain JIT-planned.
