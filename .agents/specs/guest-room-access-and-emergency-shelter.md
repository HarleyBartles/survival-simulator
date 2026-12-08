# Guest room access and emergency shelter

## Purpose

Define how guests find a private room, request entry, respond to a refusal, and seek shelter during danger without treating room knowledge as consent. Establish the room-access boundary needed by stage 5d before staff duties, progressive infection and broader shelter behavior are added.

This design follows the accepted family and temporary-care behavior in ADR-0007 and the room-access boundary in [ADR-0009](../../docs/decisions/0009-separate-room-knowledge-and-entry-permission.md).

## Existing model and accepted boundaries

- Each guest party is assigned one private bedroom. A guest's assigned room is not necessarily their current location.
- Guests initially know their own room and public areas. They may later know another room's location from their own initial-party knowledge, observation or a named report.
- Room location knowledge does not grant entry. A visitor asks at a locatable door; a resident may admit or refuse them.
- A refusal or lack of response does not grant access. The visitor remains outside and makes another decision.
- Temporary-care reunion already requires real co-location and legal door access. Stage 5d must not infer that the missing guardian is inside or expose another person's actual location.
- Staff role access is distinct from guest consent and navigation knowledge. Under Accepted ADR-0009, housekeeping and managers have work access, security may enter without invitation only for a directly observed immediate safety threat and cannot override an explicit resident refusal, and kitchen and restaurant roles have no routine guest-room access.
- Immediate danger can make a shelter request relevant. It does not silently override a host's explicit refusal.
- A security worker's direct observation stays eligible for five simulation minutes and must still be present in that worker's observations when entry is offered and checked. An emergency-shelter host sees the visitor's stated account, not an unobserved world fact.

## Request and admission flow

1. A guest can route to a room door only if the person knows the assigned room through their party or has learned its location from a recorded observation or report. Learning the room location adds enough door/route knowledge to reach the door, not permission to cross it.
2. At the door, the visitor chooses whether to ask for entry. The typed request names the visitor group and a supported purpose such as a social visit, family reunion, or emergency shelter. It does not assert that anyone is currently inside.
3. A capable resident who can perceive the request receives a host decision. One capable adult resident may consent for the shared room. A guardian decides for children younger than 13. Teenagers aged 13-17 decide whether they personally participate; adult consent does not compel them to interact or stay. Their packet contains the visitors, stated purpose, visible danger, household members whose safety is relevant, and only what that host knows. The engine offers admission or refusal; Jev cannot invent another visitor or grant access to other rooms.
4. Admission grants passage only to the named visitor group for this room visit. The engine carries the visitors through the known route and re-secures the physical door after they cross. Refusal or timeout does not open the door. The visitor receives an outcome and chooses whether to wait with a stated purpose, leave, seek another option, or continue an eligible reunification/shelter intention.
5. Permission ends when the admitted visitors leave the room. It cannot be reused for re-entry or passed to people not named in the request. If the host leaves before deciding, dies, turns, escapes or becomes unable to respond, no consent is inferred; the request expires and the visitors remain outside. A non-response also expires after the bounded request period.

The proposed sequence minimizes repeated Jev calls: the visitor chooses to ask; the host chooses to admit or refuse; a successful admission mechanically completes the already chosen visit approach. Immediate material danger can interrupt either person's timed activity through existing observation rules.

## Emergency shelter

- Offer the emergency purpose only when the visitor has observed an immediate threat or an existing urgent-shelter condition. Do not use hidden infection, room occupancy or another person's private intent to create it.
- The host sees the emergency basis only if it is directly communicated or perceptible from the host's location. The visitor may not claim a fact they do not know.
- The host may refuse. The engine must not force entry; the visitor then receives feasible choices based on their own known routes and observations.
- Guardian travel remains governed by the age-aware family request and response flow. The door request identifies the actual participating family group after child responses and guardian review; arriving at the door never silently bypasses a child's required response.
- A request to a room with no responding resident yields no access. Lack of an answer never reveals that the room is vacant.

## Staff access

Staff access matrix:

| Role | Guest-room access |
| --- | --- |
| Housekeeping | Work access |
| Manager | Work access |
| Security | May enter without ordinary invitation only for a directly observed immediate safety threat; an explicit resident refusal blocks entry |
| Kitchen, restaurant, maintenance, first aid | No routine guest-room access |

Role access must not reveal room occupancy or current locations. Security's narrowly scoped threat response does not create a general master key and does not permit forced entry over an explicit refusal. This iteration does not create shifts, assignments, reporting lines or internal communications; those remain stage 6.

## Durable state and presentation

Keep these facts distinct in snapshots and event history:

- room assignment and observer-owned room-location knowledge;
- a pending request, its visitor group, room, purpose, host and status;
- the host's recorded admission/refusal and its observation basis;
- visit permission and its start, crossing and end state;
- physical door state, including whether it is open, locked or barricaded.

Record requests, host responses, entries, exits, refusals, expirations and staff entries with actor IDs, room, time, purpose, source and event IDs. Replay and forks consume recorded decisions and events; they do not issue new Jev calls. The timeline and person detail should explain who requested entry, who responded, who entered, and whether the permission remains active. These privacy limits govern autonomous people and Jev packets: the human operator's existing playback/map remains a world-state view and may show actual locations and recorded access events. Keep that distinction explicit in the UI; do not let observer-facing truth become character knowledge.

The current Phaser map already uses dot fill for guest versus staff and the outer ring for infection/health status. Keep that encoding and its legend/hover status when adding room-access details; access history belongs in the selected-person detail and timeline rather than another ambiguous marker color.

## Settled design rules

- One capable adult resident may consent to a named visit into the shared room. Guardians decide for children younger than 13. Teenagers aged 13-17 decide whether they personally participate; consent for the shared room does not compel their involvement.
- Security may enter without ordinary invitation only when the worker directly observes an immediate safety threat at the room within the five-minute observation window. An explicit refusal by a capable resident blocks entry. The engine offers other feasible responses rather than forcing the door.
- A grant covers only the named visitors for one visit and ends when they leave. Re-entry needs a new request and grant.
- A pending request expires after a bounded response period. The visitor then makes a new decision; waiting is offered only when tied to a concrete expected event.

## Acceptance criteria

- A person who knows another room can reach its door without gaining entry permission.
- An assigned resident can enter their own room, and an occupant can exit it, without a visitor grant; neither path permits entry to another room.
- A visitor's request reaches only a resident who can perceive it; the packet does not reveal hidden occupancy.
- Admission is limited to the named group, room and purpose; physical door security is restored after passage.
- Refusal, no response, a stale request, or a missing host never permits movement through the door.
- Emergency shelter is offered only from the visitor's observed situation and never silently overrides a refusal.
- Role access is checked independently of room knowledge and ordinary guest consent.
- Family travel, child responses, temporary care, replay and the event timeline remain consistent with the recorded access request and response.
- Tests prove the blocked-entry path is reached, a deliberately removed access check makes them fail, and a refused request cannot produce the same entry outcome by another path.
