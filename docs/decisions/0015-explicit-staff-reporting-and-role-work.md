# ADR-0015: Represent staff reporting lines and duties explicitly

- Status: Superseded by [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md)
- Date: 2026-12-09
- Supersedes: None
- Amends: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md)

## Context

The hotel already has kitchen, restaurant, maintenance, security and first-aid staff, but shared work behavior is concentrated on housekeeping and reception. A role label alone does not explain who directs whom or what responsibility a person is carrying. The design must also retain individual choice under duty, need and perceived danger.

## Options considered

- Add a separate behavior script for each job: directly describes each duty but duplicates task timing, interruption, recovery and reporting behavior.
- Use shared tasks with role-specific typed templates and explicit direct reporting lines: common ownership and timing semantics remain reusable, while job-specific requirements and effects stay inspectable.
- Infer authority from job title or personal trust: less stored structure, but makes task authority implicit and conflates organizational responsibility with social relationship.

## Decision

Represent each staff member's department, job title and optional direct supervisor as explicit scenario profile data, separate from personal relationships and trust. Generate routine and event-driven duties from typed task templates using the existing shared task lifecycle. Templates define job eligibility, schedule or trigger, work location, requirements, duration or completion condition, interruption behavior and typed outcome.

A supervisor may offer eligible work to a direct report. The offer does not force acceptance or transfer ownership; existing task acceptance and handover rules remain authoritative. Supervisors receive bounded roster and task facts, not a worker's live needs, location, health, activity or hidden observations. The reliable department work list from ADR-0010 remains the initial delivery abstraction and exposes only its task facts. Physical phones, radios, shift handovers and their failure modes are implemented in a later 6f plan.

## Consequences

Staff organization and task templates are persisted simulation state and must be seeded deterministically, versioned and preserved through replay. Jev receives the person's own job and relevant known supervisor/task information, with scale and field semantics described in the decision contract. The engine continues to determine task feasibility and physical effects. A staff role or supervisor link does not itself wake a decision or reveal current worker availability. Later communication devices can change task delivery without changing task ownership semantics.
