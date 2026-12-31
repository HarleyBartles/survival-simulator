# ADR-0094: Let accepted manager work offers travel to the task post

- Status: Accepted
- Date: 2026-12-31
- Amended by: [ADR-0095](0095-v3-engine-driven-management-work-dispatch.md)
- Supersedes: None
- Amends: [ADR-0078](0078-v3-manager-directed-demand-work.md), [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md)

## Context

ADR-0078 allows managers and deputies to contact qualified staff with specific real work and requires acceptance-time validation of current duty, physical, travel, and interruption conditions. The user clarified that staff may be contacted anywhere in the hotel. A recipient who accepts can travel to the task post; location should not suppress a valid offer merely because the recipient is away. Run 28 showed the gap for on-duty cooks reading in the lobby, while reception service still required the receptionist to be at the lobby before an accepted offer could begin.

Kitchen work already has a durable cook-return journey. Housekeeping starts a routed room visit after acceptance. Reception has no equivalent path, and a receptionist in travel needs the accepted check-in, recipient, route, and arrival boundary to survive worker replacement.

## Options considered

- Keep location as an offer-time restriction. This leaves eligible on-duty people away from their posts invisible to managers and deputies, even though the accepted task can be reached.
- Start work immediately at the recipient's current location. This violates domain physical prerequisites, especially kitchen preparation and reception service.
- Keep offers location-agnostic and let each task domain own its accepted travel, arrival, and demand revalidation. This matches the existing kitchen and housekeeping paths and adds only the missing reception journey.

## Decision

For supported first-hotel v3 Runs, manager and deputy work offers are location-agnostic for qualified staff who can reach the relevant task post. The decision packet remains specific to one real task and recipient and does not reveal unrelated live location or private state. A reachable recipient can choose whether to accept or decline. Acceptance rechecks current qualification, scheduled or voluntary commitment, conflicting accepted work or personal activity, task availability, and route. It starts a durable domain-owned route when the recipient is not at the post; the task does not start until arrival prerequisites are rechecked.

Kitchen work continues to use the saved cook-return journey and rechecks the seated order, route, commitment, own-meal conflicts, and post at arrival. Housekeeping continues to use its routed visit and current obligation, access, and route checks. Reception uses a saved receptionist-return journey tied to the accepted check-in and choice. Arrival rechecks the route, current commitment, waiting or paused check-in, patience deadline, and competing reception service before placing the receptionist at the lobby and starting service. A failed arrival leaves the task unclaimed and records an unavailable outcome. Kitchen and reception share one route validator that confirms the accepted path and duration still match the currently open deterministic route. Their task availability, commitment, terminal event, and outcome handling remain in their owning domain. Personal reading may be interrupted through the existing accepted-work path; unrelated activities remain governed by their current domain interruption rules.

Off-shift reception and kitchen help remains voluntary where their existing contracts allow it. A route does not convert volunteering into scheduled duty. This decision does not add contact devices or conversation, broaden task types, change task durations, or define new interruption rules for meals, sleep, or other activities.

## Consequences

- Manager eligibility is based on role, task commitment, active work, and reachability rather than current presence at the post.
- Every remote acceptance has a durable arrival boundary, causal acceptance and arrival/unavailable events, recovery from SQL state, and a projection of active travel. Kitchen and reception share only the saved-route validation seam; task-specific state and outcomes stay domain-owned.
- Each task domain retains authority for its demand and outcome; the shared offer layer does not become a second work engine.
- Tests must prove a remote recipient can accept and travel, that arrival starts only still-valid work, and that current local paths and voluntary/duty distinctions remain intact.
