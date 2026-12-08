# ADR-0009: Separate room knowledge and entry permission

- Status: Proposed
- Date: 2026-12-08
- Supersedes: None
- Amends: ADR-0007

## Context

Family separation and reunification now stop at closed guest-room doors. The current hotel graph represents a door's physical lock and grants staff `master_key` possessions, but it has no guest request, host response, or visit-scoped permission. Navigation knowledge and authority to cross a door must remain distinct: seeing someone enter a room can justify going to that door without granting entry. Immediate danger may make a room worth requesting as shelter, but it does not establish the host's consent or reveal who is inside.

## Options considered

- Treat a known room, relationship, or emergency as sufficient access. This reduces interaction steps but conflates knowledge with consent and can expose private occupancy.
- Keep the existing physical key model and extend `master_key` by role. This preserves simple door checks but cannot distinguish ordinary guest visits from staff purpose or a bounded emergency admission.
- Record typed room-entry requests, explicit host responses, scoped guest access, and role-purpose staff access separately from room knowledge and physical door state. This is more state to replay and test, but keeps consent and routing explainable.

## Decision

The proposed direction is to advance new runs to one current snapshot and Jev person-state version, with no old-snapshot reader or migration. Keep room assignment, room-location knowledge, permission to enter, and the physical state of the door as separate facts.

A guest may request entry only at a room door they can locate from their assignment or a recorded observation/report. The request identifies its named visitor group and purpose. An eligible resident receives a typed Jev choice to admit or refuse. A refusal or lack of response leaves the group outside and makes the visitor decide what to do next. Neither a relationship nor immediate danger silently opens a door. A danger the visitor has actually perceived may make an emergency-shelter request available; it does not override an explicit refusal.

Any grant is limited to the named room, visitors and visit. It does not grant route knowledge to unrelated people, authority to admit additional visitors, or general access to other rooms. The intended lifecycle is that permission lasts while the named visitors remain inside and cannot be reused after they leave; physical doors re-secure after the admitted group crosses. Family admission uses the existing child-response and guardian-review flow before travel begins.

Staff access remains separate from guest consent and room knowledge. Housekeeping and hotel management may receive work access; security access must have a defined security purpose; kitchen and restaurant roles receive no routine guest-room access. The exact authority of multiple adult residents, the security trigger, and the door-permission lifecycle require confirmation before implementation.

Room requests, responses, entry, exit and permission revocation are durable, attributed events. Jev receives only the deciding person's own observations, the request or response they can perceive, relevant household state and engine-generated choices. The engine enforces route feasibility, guest consent, role rules, physical door state and event ordering.

## Consequences

- People can know where a room is without receiving permission to enter it.
- Invitations, refusals and emergency-shelter requests become explainable and replayable, including family groups.
- The old global `master_key` shortcut must be replaced with explicit role-purpose checks.
- Door state and visit permission require durable cancellation and replay rules; a grant cannot leave a door freely traversable by bystanders or infected people.
- This ADR stays Proposed until host authority, security access and permission lifetime are accepted and the design/spec are aligned.
