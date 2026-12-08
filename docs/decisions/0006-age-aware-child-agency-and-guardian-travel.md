# ADR-0006: Model age-aware child agency and guardian-led travel

- Status: Accepted
- Date: 2026-12-07
- Supersedes: None
- Amends: ADR-0005

## Context

Children share rooms and care relationships with their guardians, but a guardian's ordinary travel choice previously had no explicit way to account for a present child's wishes or ability to participate. Moving the guardian immediately could silently separate them from a child; requiring every child to choose independently would give very young children unrealistic control. Travel also needs to remain replayable and respect the hotel's known corridor, stair and door topology.

## Options considered

- Move guardians and dependents together automatically: simple, but hides disagreement and can move children whose age or response should matter.
- Give every child the same independent travel choice: exposes agency, but ignores age and places adult-level navigation and responsibility on infants and younger children.
- Use age-banded typed responses, guardian reconsideration and an engine-resolved shared journey: records disagreement while keeping care, feasibility and movement within explicit engine rules.

## Decision

Advance the sole current snapshot and person-state contract to version 8. Do not read or migrate previous snapshots; disposable local runs can be cleared when the version changes. Keep the hotel mechanics in the shared v4 domain and inject version-specific choices and resolution through explicit seams.

When a guardian proposes a feasible trip, store a deterministic request before moving anyone. Automatically include present dependent children ages 0-6. Children ages 7-12 respond to the current proposal with a typed choice to follow, hesitate or refuse. Teenagers ages 13-17 can follow, hesitate, refuse, propose one engine-supplied alternate destination, or retain independent agency. Wait for invited responses before asking the guardian to proceed with willing members, stay with dependents, or accept a proposed alternative. While a request awaits responses or guardian review, it is the guardian's only active travel choice; do not start overlapping travel or care proposals. A refusal applies to that request; it does not end care responsibility or permanently prevent later travel. A guardian's proposal is an observable request to each child whose response is required. Record that request in the child's pending observations and make the response decision eligible immediately, even during a timed rest or wait; do not erase the child's existing observations. If the child declines or hesitates, the existing timed activity continues and owns its scheduled completion. A child in a still-valid unresolved request cannot be enrolled in a second same-time guardian proposal; the other guardian may proceed with remaining available participants. A traveling journey reserves only its actual members, and releases them on arrival, interruption or cancellation. Visibly co-present companion contact remains local even when stored last-known locations are stale. When a guardian stays after a child's hesitation or refusal, record the attempted approach and responses, and apply the configured retry delay to that same approach while keeping alternatives available. If death, turning, separation, concealment or a material observed danger invalidates an open request, the engine durably cancels it before resolving ordinary choices; later clearing the observation does not revive it.

The engine persists the request, responses, group journey, members, route, interruptions and outcomes. It uses the guardian's known route, carries willing family members along it, and synchronizes each corridor or stair edge to the slowest member. If the guardian accepts a teenager's alternate destination, retarget the group's actual route and the guardian's travel activity to that accepted destination. It records a group interruption if an edge is blocked, a member perceives an interrupting danger, or a member becomes unable to travel. It does not teleport anyone or silently change guardian links. People receive only observations available to them; unrelated bystanders learn only what they can perceive. If an invited member has independently started travelling when the group is resolved, preserve that trip, omit the person from the new group and record the outcome. If the guardian chooses to start the group while already travelling, record the interruption and follow the new group choice.

Jev receives typed choices built by the engine and only the profile, relationship, request and observations known to the deciding person. It does not assign care, choose an illegal destination, move a person or determine a physical outcome.

## Consequences

- Family requests and group journeys are serializable and replay without provider calls. Invalidated requests receive a persisted cancellation status and event before the triggering observation can be cleared.
- Children gain age-appropriate agency while guardians can explicitly reconsider after hesitation, negotiation or refusal.
- Group travel follows the guardian's knowledge; young children need not independently know every edge of the route they follow.
- Shared journey timing, event records and the timeline preserve individual people and locations while making the group decision legible.
- Temporary caregivers, reunification, room-entry consent and staff access remain separate later decisions. Progressive infection and symptoms are not part of this ADR; a later infection decision must expose a dependent child's observed condition to a guardian without exposing a hidden prognosis.
- Version 8 has no old-snapshot reader. The API, worker, Jev validation and playback must use the same current snapshot and context semantics.
