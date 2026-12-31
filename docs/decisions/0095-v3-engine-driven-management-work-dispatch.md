# ADR-0095: Dispatch management work offers from the engine

- Status: Accepted
- Date: 2026-12-31
- Supersedes: [ADR-0078](0078-v3-manager-directed-demand-work.md)
- Amends: [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md), [ADR-0094](0094-v3-location-agnostic-manager-work-offers.md)
- Amended by: [ADR-0097](0097-v3-multi-slot-cooking.md)

## Context

ADR-0078 made a manager or deputy D1 choice select a task and recipient before an employee could respond. Run 31 exposed a reachability problem: a manager packet presented many kitchen offers alongside housekeeping, and after housekeeping was selected, seated breakfast work remained unassigned while cooks were away from the kitchen. A person-facing managerial choice should not be the scheduler for independent demand-backed work. Managers and deputies know operational demand and can contact staff, while staff retain personal choice about accepting a specific task.

Accepted remote work already has domain-owned routes and arrival revalidation for cooks and receptionists. Housekeeping already offers its role-specific due work to eligible housekeepers and starts a routed visit. These paths should remain responsible for task mechanics and should not be replaced by a second generic work engine.

## Options considered

- Keep task and recipient selection in a manager/deputy D1 choice. This preserves explicit managerial discretion but can leave unrelated due work undispatched and makes provider selection govern routine work routing.
- Automatically assign work to staff. This avoids the dispatch gap but removes the employee's meaningful accept or decline choice and conflicts with the existing work ownership model.
- Let the engine discover actual eligible work and deliver a specific offer through the management work queue. The recipient still decides whether to accept, and the existing domain owns execution, travel, revalidation and outcome.

## Decision

For supported first-hotel v3 Runs, the engine deterministically discovers live demand and eligible staff, then delivers specific management work offers without freezing or resolving a manager/deputy D1 choice. This is a work-routing mechanic, not a seeded random choice or a simulated phone, radio, conversation or forced managerial action. The offer event records `management_work_queue` as its source. It does not invent a named human sender; manager and deputy remain the roles with operational knowledge of the work.

Offer selection uses stable task and recipient ordering. It does not create another pending offer for the same task, send multiple pending offers for one task, or give one staff member multiple pending offers. A prior decline or unavailable response prevents that same person/task pair from being offered again, while the still-live task remains available to other qualified staff. A task selected by one domain cannot suppress unrelated due work in another domain.

The engine contacts qualified on-duty staff wherever they are in the hotel when the task's domain can establish a route. Existing local role choices continue to handle work at the post. At acceptance, the domain rechecks task demand, recipient eligibility and commitment, physical access, route and interruption conditions. Remote cooks and receptionists use their persisted return journeys. Housekeeping keeps its role-specific due-work choice and routed visit. An accepted offer never starts work before its task post and arrival checks.

Off-duty kitchen help remains voluntary. A cook may receive an offer only after a seated order has remained unaccepted for 300 simulated seconds. The seat time is persisted so the threshold is exact and recoverable. Scheduled cooks are considered before off-duty volunteers. Reception may invite voluntary help for real check-in demand when no on-duty receptionist can take the work. These offers do not convert breaks or off-duty time into scheduled duty.

Off-duty housekeeping escalation is not assigned the kitchen's five-minute timer. A future policy must derive it from real backlog and remaining scheduled capacity. Until that policy is specified and implemented, this decision does not create off-duty housekeeping offers. Existing on-duty housekeeper work remains available through its current role path.

The recipient receives only the task facts and personal commitment context needed to decide. Accept and decline remain distinct choices. Decline leaves still-live demand available to another qualified recipient. Acceptance starts the owning domain's existing journey and records the offer, response, task and outcome through causal event links. Worker replacement resumes from persisted offer and journey state without duplicate dispatch or task start.

## Consequences

- Routine management offer routing is deterministic and no longer depends on a manager/deputy provider choice.
- Provider choice remains at the person who accepts or declines the specific task.
- The offer record and event represent a management queue source rather than attributing a physical communication action to a manager or deputy.
- Seated kitchen demand can reach remote on-duty cooks; off-duty cook offers have an exact five-minute persisted threshold.
- Reception and housekeeping retain their distinct duty, task and physical rules. Off-duty housekeeping escalation remains future work until a backlog/shift-capacity rule is defined.
- Tests must establish end-to-end dispatcher reachability with no manager D1 packet, deterministic ordering and idempotent recovery, plus recipient response, remote travel and existing domain revalidation.
