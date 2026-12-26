# Hotel staff roles and communications

Status: agreed direction for stages 6f.1 and 6f.2. Detailed implementation scope is planned just in time against the current ruleset and run evidence.

## Aim

Make hotel roles produce sustained, visible work and make staff direction intelligible. A head chef and cooks should behave as staff with a shared responsibility, rather than several people carrying a role label without duties. Later, staff communications must depend on physical devices and actual delivery so failures can change what people know and can coordinate.

## Stage 6f.1: reporting lines and role duties

Use the existing shared work-task lifecycle from ADR-0010. A task template describes eligible jobs, department, schedule, location or target, requirements, duration or completion condition, progress, interruption, failure and a typed result. The engine creates and advances tasks; Jev chooses whether to take, continue, hand over or leave work when a meaningful choice is due. Personal needs, perceived danger and duty remain competing factors.

Each staff profile has a department, job title and optional direct supervisor ID. This is organizational structure, not a personal trust relationship. Employees know their own job and supervisor. A supervisor sees stable staff identity and job facts, not workers' live needs, location, health, activity or hidden observations. For the v3 manager-directed demand-work slice, the hotel manager and deputy manager may immediately offer one specific existing demand-backed task to any qualified staff member, regardless of direct-report relationship. An instruction is an offer and does not transfer task ownership until the worker accepts it. The accepted scope is recorded in [ADR-0078](../../docs/decisions/0078-v3-manager-directed-demand-work.md).

Keep the existing 100-person scenario and staff counts. The current four kitchen staff become one head chef and three cooks. Other existing staff roles remain distinct and gain recurring or event-driven tasks through the shared task mechanics. Start with concrete routine responsibilities for food preparation, restaurant service, building inspection and security rounds. A first-aid response is event-driven and based on an observed or received need; do not make the first-aid worker repeatedly decide to stand by. Keep existing housekeeping, reception and manager behavior intact.

The current reliable, department-scoped work-list abstraction remains the way a task becomes visible in this stage, as accepted by ADR-0010. It exposes only task facts and updates, not global world state. Physical phones, radios, direct messages and communication failure are deferred to 6f.2. This keeps the initial duty behavior independently inspectable before adding device delivery and channel arbitration.

## Stage 6f.2: shifts, devices and communication delivery

Add bounded day/evening shift coverage to the role schedules and record handover of active duties, pending requests and relevant reports. Shift handover communicates only the facts actually shared; it does not copy global state or imply that the incoming worker personally witnessed earlier events. Use fixed phones at named hotel locations and portable radios held by named staff. A transmission records sender, intended recipients, actual recipients, channel, content/source, start and delivery times, and outcome. Knowledge changes only for actual recipients and anyone who can hear a receiving device under the scenario rules. An unanswered call or failed transmission does not reveal why it failed.

Model device availability and power as world state. Radios share an initial channel; simultaneous attempts use a seeded deterministic tie-break and record the losing senders' knowledge of whether their transmission went out. Queueing or retry remains bounded and has explicit cancellation and interruption rules. Record emitted sound at device locations; detailed sound propagation and zombie response remain stage 7 work.

## Boundaries

- Tasks, schedules, physical consequences and delivery are engine mechanics; Jev makes person-specific choices among feasible options.
- A reporting line conveys authority to offer work, not knowledge of a worker's current state and not guaranteed obedience.
- The department task list is reliable only for the scoped task facts already accepted. It is not a replacement for observed events or a global bulletin.
- Preserve event provenance from task source or observation through assignment, response and outcome so stage 6e traces can explain the work.
- Do not alter family relationships, room access, infection timing or social trust in these stages.
- Do not reuse a large generic procedure that hides task semantics. Common timing and ownership mechanics are shared; task outcomes remain explicit and typed.

## Roadmap and finite closure

Stage 6f contains exactly two implementation plans. Plan 6f.1 covers reporting lines and role duties and includes a calm-hotel inspection checkpoint. Plan 6f.2 covers physical communication devices, delivery/failure and shift handover communication. Stage 6f closes when those plans pass their bounded acceptance checks and the communications results remain observable in a recorded run. Any further scope requires a roadmap update; stage 6g follows immediately after 6f.
