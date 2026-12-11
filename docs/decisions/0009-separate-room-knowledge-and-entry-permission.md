# ADR-0009: Separate room knowledge and entry permission

- Status: Accepted
- Date: 2026-12-08
- Supersedes: None
- Amends: ADR-0007
- Amended by: [ADR-0010](0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0032](0032-personal-use-of-assigned-bedrooms.md)

## Context

Family separation and reunification now stop at closed guest-room doors. The current hotel graph represents a door's physical lock and grants staff `master_key` possessions, but it has no guest request, host response, or visit-scoped permission. Navigation knowledge and authority to cross a door must remain distinct: seeing someone enter a room can justify going to that door without granting entry. Immediate danger may make a room worth requesting as shelter, but it does not establish the host's consent or reveal who is inside.

## Options considered

- Treat a known room, relationship, or emergency as sufficient access. This reduces interaction steps but conflates knowledge with consent and can expose private occupancy.
- Keep the existing physical key model and extend `master_key` by role. This preserves simple door checks but cannot distinguish ordinary guest visits from staff purpose or a bounded emergency admission.
- Record typed room-entry requests, explicit host responses, scoped guest access, and role-purpose staff access separately from room knowledge and physical door state. This is more state to replay and test, but keeps consent and routing explainable.

## Decision

Advance new runs to one current snapshot and Jev person-state version, with no old-snapshot reader or migration. Keep room assignment, room-location knowledge, permission to enter, and the physical state of the door as separate facts.

A guest may request entry only at a room door they can locate from their assignment or a recorded observation/report. The request identifies its named visitor group and purpose. An eligible resident receives a typed Jev choice to admit or refuse. A refusal or lack of response leaves the group outside and makes the visitor decide what to do next. Neither a relationship nor immediate danger silently opens a door. A danger the visitor has actually perceived may make an emergency-shelter request available; it does not override an explicit refusal.

Any grant is limited to the named room, visitors and visit. It does not grant route knowledge to unrelated people, authority to admit additional visitors, or general access to other rooms. Permission lasts while the named visitors remain inside and ends when they leave; physical doors return to their prior secured state after passage. Family admission uses the existing child-response and guardian-review flow before travel begins.

One capable adult resident may consent to a named visit into a shared guest room. A guardian decides for children younger than 13. Teenagers aged 13-17 decide whether they personally participate in a visit; adult consent to the shared room does not compel a teenager to interact or remain present. A teenager who is the only capable resident present may decide for their own participation, while a guardian remains responsible for younger children.

Staff access remains separate from guest consent and room knowledge. Housekeeping and hotel management may receive work access; security may enter without an ordinary invitation only when a worker directly observes an immediate safety threat at that room. An explicit refusal by a capable resident blocks entry, including for security. Kitchen, restaurant, maintenance and first-aid roles receive no routine guest-room access; an exceptional visit requires a separately valid invitation or emergency authority.

For the first implementation, a security observation remains eligible for five simulation minutes after it was recorded. The observation must still be present in that worker's own pending observations when the entry choice is offered and when the bedroom crossing is checked. Emergency-shelter choices likewise require the visitor's own recent observation; the visitor's stated reason is reported to the host as the visitor's account, not as a fact the host independently witnessed.

Room requests, responses, entry, exit and permission revocation are durable, attributed events. Jev receives only the deciding person's own observations, the request or response they can perceive, relevant household state and engine-generated choices. The engine enforces route feasibility, guest consent, role rules, physical door state and event ordering.

An admission applies to the named visitor group for one visit. It remains valid while those visitors are inside and ends when they leave; it cannot be reused for re-entry or extended to unnamed people. After passage, the door returns to its prior secured state. If the host does not respond within the bounded request period, the request expires without entry and the visitor receives feasible next choices. Waiting is offered only where a concrete expected event exists.

## Consequences

- People can know where a room is without receiving permission to enter it.
- Invitations, refusals and emergency-shelter requests become explainable and replayable, including family groups.
- The old global `master_key` shortcut must be replaced with explicit role-purpose checks.
- Door state and visit permission require durable cancellation and replay rules; a grant cannot leave a door freely traversable by bystanders or infected people.
- The rule gives households a clear consent authority while preserving teenagers' personal agency. It allows narrowly scoped security response to observable danger without giving security a general master key or allowing forced entry over an explicit refusal. Visit-scoped grants are replayable and prevent a door from remaining open as a side effect of a past decision. The engine must preserve the prior door state and distinguish access authority from room-location knowledge.
