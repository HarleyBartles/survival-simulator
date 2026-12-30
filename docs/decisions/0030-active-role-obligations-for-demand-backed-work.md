# ADR-0030: Keep demand-backed role obligations active during a shift

- Status: Accepted, amended by [ADR-0056](0056-meal-window-duty-and-cooking-takeover.md), [ADR-0078](0078-v3-manager-directed-demand-work.md), and [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md)
- Date: 2026-12-11
- Supersedes: [ADR-0015](0015-explicit-staff-reporting-and-role-work.md)
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0025](0025-recurring-staff-shift-schedules.md), [ADR-0029](0029-durable-demand-backed-meal-service.md)

## Context

The v2 model now has typed jobs, reporting, two recurring shifts, reusable staff tasks and voluntary personal needs. A recent live meal-service run created real guest demand and eligible cook work, but no food was prepared. Cooks deferred the task and remained in open leisure/resource-wait activities; their review events occurred without a later decision being frozen. A task option that can disappear behind an open activity does not model a functioning duty roster.

F.E.A.R.'s goal-oriented AI is a useful pattern for prioritizing competing goals and replanning when circumstances invalidate an approach. It does not model hotel jobs, shift rosters or a normalized duty scalar. We use the pattern as inspiration, not as a prescription for the hotel's work model.

## Decision

Treat real work due during a person's scheduled shift as an active role obligation when actual world demand creates it. Keep the obligation and its review trigger durable and visible to the worker at the appropriate boundary even when another activity is open. While suitable work is due, discretionary recreation is not an alternative to that duty; preserve independently eligible urgent needs and safety responses by their own rules. When no work is due, an on-duty worker may choose ordinary pressure-backed personal activity. An off-duty worker has no duty obligation, but may voluntarily accept real outstanding work when present, qualified and able; that choice does not count as scheduled coverage.

Off-duty status removes the obligation. An off-duty employee who is physically present, qualified and able to complete actual outstanding work may be offered an explicit voluntary-help choice; the work must not be presented as required duty, and the employee remains free to choose personal activity. A person who is off site cannot volunteer for a hotel task until they return.

Deferral can be meaningful, but it must schedule reconsideration and cannot make ordinary calm service remain unperformed indefinitely. When a worker selects a typed activity explicitly allowed to precede due work, re-review the task when that activity is expected to complete, not after a generic snooze interval. Keep only activities with a meaningful, bounded state change eligible under that rule; water clears thirst, while shelter lowers perceived danger. A repeated choice therefore changes the pressure that caused it, or a new world event supplies a new reason. If another activity type is ever allowed to precede due work, its completion and interruption semantics must be bounded and covered by the same review path. Ground task importance in the actual task, workload, due time, remaining shift and prior outcomes as supported by that role's work model. Do not add a generic normalized duty pressure by default. A job title alone does not create a task, force task acceptance, or expose coworkers' private state. The engine retains authority over role eligibility, task prerequisites, access, time, ownership, interruption and outcome; the decision provider chooses among the feasible options.

Bootstrap must reflect the scheduled work and shift state that would ordinarily exist before 18:00, using deterministic seeded mechanics and the same catalog meanings where possible.

## Consequences

- A worker cannot lose a due task review because an unrelated open activity excludes them from decision freezing.
- If accepting due work interrupts a discretionary activity, the previous activity's remaining time, resource release and causal interruption are recorded; activities never overlap for one person. Non-interruptible activity states make task acceptance unavailable until their explicit completion or failure.
- Normal calm-hotel acceptance must show actual role work progressing under real demand, not just shifts, task definitions or offered options existing in state.
- Deferral is a finite action tied to completion of a meaningful pressure or safety activity; the event trace records the reason and review time, so an unchanged snooze loop cannot hide unserved demand.
- Tests and traces distinguish no work being due, work being infeasible, a deliberate deferral, a lost wakeup, and work completed.
- Work is not auto-executed from employment alone, but suitable demand-backed shift work takes priority over discretionary recreation. The worker still chooses among feasible work and independently eligible urgent needs; interruption policy remains explicit.
- On-duty work and off-duty volunteer work are different typed reasons for eligibility and must be visible as such in the packet and trace.
- Duty urgency representation remains evidence-led. A generic duty scalar, GOAP planner or role-specific hardcoded loops are not selected by this ADR.
- Bootstrap updates are considered whenever a live schedule, routine or ordinary activity changes.

## References

- [F.E.A.R. Three States and a Plan](https://www.gamedevs.org/uploads/three-states-plan-ai-of-fear.pdf)
- [F.E.A.R. designer diary: A Study of Smart AI](https://www.gamespot.com/articles/fear-designer-diary-2-a-study-of-smart-ai-part-ii/1100-6134022/)
