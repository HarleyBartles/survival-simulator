# ADR-0010: Staff work as shared tasks with individual decisions

- Status: Accepted
- Date: 2026-12-08
- Supersedes: None
- Amends: [ADR-0009](0009-separate-room-knowledge-and-entry-permission.md)
- Amended by: [ADR-0015](0015-explicit-staff-reporting-and-role-work.md), [ADR-0023](0023-persist-scoped-room-visit-requests.md), [ADR-0077](0077-v3-no-response-housekeeping-entry.md), [ADR-0078](0078-v3-manager-directed-demand-work.md)

## Context

Staff need duties that persist, take time and respond to changing circumstances. A housekeeper repeatedly travelling between rooms illustrates why room access alone is not a completed duty. Staff must act on their own information and retain agency under pressure.

## Options considered

- Role-specific scripts can produce routine movement but duplicate lifecycle rules and make interruptions and handovers difficult to explain.
- Shared tasks with role-specific purposes, engine mechanics and individual Jev choices support different kinds of work while preserving agency, at the cost of explicit task and knowledge state.

## Decision

Use shared, recorded task ownership, progress, assignment and handover semantics across roles. The engine offers feasible work and resolves time, access and physical outcomes; Jev chooses from the person's perspective when a meaningful decision is due. Staff may accept, decline, pause, defer or abandon work. Each person owns at most one task at a time, active or paused; a paused task must be resumed, deferred or released before another claim. This keeps ownership visible through the single paused-task reference. Department work lists are a reliable initial abstraction; event knowledge and requests still require a plausible source or delivery.

Amend ADR-0009 for authorised housekeeping cleaning visits: staff knock and wait, then may choose to use their work key after no answer. Silence is not evidence of vacancy. An observed refusal still blocks entry, and physical barriers remain effective. Guest visits and security access retain ADR-0009's existing rules.

## Consequences

Tasks and their transitions must be recorded, replayable and scoped to what staff know. Scheduling, claims, deferral reviews, communication and concurrent decisions need explicit resolution. This adds state and design work but enables multiple roles to use shared mechanics and makes duty decisions inspectable. Later communication failures can replace the reliable work-list assumption.
