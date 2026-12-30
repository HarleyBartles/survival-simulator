# ADR-0084: Offer voluntary guest reading in known hotel places

- Status: Accepted
- Date: 2026-12-29
- Supersedes: None
- Amends: [ADR-0060](0060-v3-durable-run-runtime-and-guest-pressure.md), [ADR-0081](0081-v3-guest-in-room-tv-recreation.md), and [ADR-0083](0083-v3-guest-recreation-pressure-growth.md)
- Amended by: [ADR-0091](0091-v3-staff-boredom-and-voluntary-reading.md)

## Context

Definition 13/ruleset v11 already supports guest boredom growth and voluntary assigned-room TV. The existing activity catalog also declares reading as a bounded recreation activity, but v3 does not offer reading and the current first-hotel v3 layout has no lounge. The user selected voluntary reading in an assigned room, the lobby, or a lounge, with restaurant reading excluded during and outside meal service. Reading material is assumed available.

The Run runtime owns durable activity deadlines and supports worker replacement. A guest must choose whether to travel and read; a shared place must not silently create a social interaction. Lobby and lounge knowledge is owner-scoped scenario information, and a room reading option must use the guest's own assignment and access. No hotel-wide seat allocation system currently governs v3 place activity.

## Options considered

- Add reading as an immediate pressure reduction without duration or place. This skips the person's choice of where to go and loses the modeled activity's time and history.
- Add a general location activity/resource allocation framework. It could support future amenities, but no current reading path needs a broad framework or chair claims.
- Add a versioned, voluntary guest reading choice at the three selected places, using the existing activity definition, Run-owned episode deadlines, owner knowledge, access checks and event history. This adds only the missing location and lifecycle fields and preserves older Run behavior.

## Decision

First-hotel definition 13/ruleset `v3.declared_hotel.v11` declares `read` in the guest's assigned room, lobby and lounge. Guests may read only at their own assigned room or at the public lobby and lounge. Restaurant reading is excluded regardless of meal-window state. Staff, group reading and automatic interaction among co-present guests are outside this decision.

Reading is offered as a voluntary recreation choice when the guest's existing recreation threshold and current feasibility rules allow it. The guest may choose a local place or a known, reachable place that requires travel. The engine derives options from owner-scoped evidence, role access, current scenario offerings and the guest's room assignment. It rechecks those facts and the saved route when the option is accepted. A stale or forged option cannot grant access to another room or the restaurant.

Use the existing typed `read` activity duration of 1,200 simulated seconds and its -0.2 recreation effect. These values remain provisional. Persist one exclusive Run-owned recreation episode with its activity code, target location, route, travel deadline, activity deadline, source choice and terminal outcome. Travel moves the guest at its saved deadline. Completion applies the activity effect once. An interruption records its cause and applies no completion effect. A guest's room response to housekeeping can interrupt reading under the existing personal-response contract. Public co-presence does not itself interrupt reading or create social history.

The lobby and lounge are declared public reading places known to guests through owner-scoped scenario/arrival evidence. The private-room option uses the guest's existing personal room assignment knowledge. The choice packet carries only the relevant owner facts. The three places do not claim or reserve chairs; no hotel-wide seat allocation is introduced. Recreation threshold, travel, activity, outcome, interruption and observer events belong to the relevant person's history and are excluded from the public Run event feed. A shared-place observation is visible only in its observer's history.

At shared-place reading start and completion, persist visible co-present observers and source-linked personal observations under ADR-0012. An observation alone does not wake another guest, interrupt reading, create a conversation, or change a relationship. Private-room reading has no bystander observation.

Definitions 11 and 12 retain their existing room-TV and pressure behavior. The new lounge and reading choices are restricted to definition 13/ruleset v11. Earlier saved Runs keep their persisted identity and TV episode history.

## Consequences

- Guests can choose a bounded leisure activity in a known private or shared place, with pressure relief and durable travel/outcome history.
- The generalized episode model must retain the original meaning of saved TV rows and projections while carrying reading activity identity for new rows.
- Owner-scoped place evidence, current access and route validation are required before a reading choice can reach the decision provider or start.
- No live frequency or preference claim follows from deterministic mechanics tests. Staff leisure, restaurant reading, reading materials and group/social behavior require separate future direction or evidence.
