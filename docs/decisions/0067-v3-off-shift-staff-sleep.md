# ADR-0067: Support off-shift staff sleep in v3

- Status: Accepted
- Date: 2026-12-23
- Supersedes: None
- Amends: [ADR-0062](0062-v3-person-chosen-sleep-and-housekeeping-dnd.md)

## Context

ADR-0062 defines v3 fatigue and person-chosen sleep for guests and explicitly leaves staff sleep outside its scope. The first-hotel roster also has scheduled staff whose fatigue grows during committed awake time. Without an off-shift response, a tired staff member remains at a due pressure boundary indefinitely. Staff sleep must fit the shared Run-owned clock and recovery protocol while keeping guest bedroom access and DND rules separate.

## Options considered

- Defer staff fatigue and sleep until every staff personal-pressure journey is ready. This avoids a partial staff lifecycle but leaves the first-hotel roster without a response to accumulated fatigue.
- Reuse the v2 exclusive staff-bedroom allocation and its consent protocol. This adds unrelated room inventory and allocation state to the v3 first hotel.
- Let tired off-shift staff choose natural sleep in the shared staffroom, with durable travel, wake, and return-to-work location state.

## Decision

New v3 staff receive deterministic per-Run, per-person hunger and fatigue profiles on the `initial-staff` draw occurrence. Guest draws continue using their existing occurrence and remain unchanged. Staff fatigue grows only across committed awake time and uses the same exact remainder arithmetic and Run-owned boundary protocol as guest fatigue.

When a staff member reaches their own fatigue tolerance while off shift, they may choose natural sleep in the unlimited-capacity staffroom or defer reconsideration for one hour. Staff on shift or on a break cannot choose sleep. Accepted staff work, cooking already underway, and housekeeping visits cannot be interrupted by a personal sleep choice. An active sleep episode suppresses another personal choice until it settles.

Each staff sleep episode persists its absolute travel and wake deadlines and the person's location before travel. At wake, the person returns to that saved location so the next scheduled work shift can find them through existing location-based eligibility. Staff sleep creates no guest room assignment and does not mutate guest DND. A replacement worker reconstructs active staff sleep deadlines from the Run-locked SQL snapshot and commits each boundary once.

Staff-specific sleep choice semantics use decision packet contract version 45. Older packet versions retain guest-only sleep validation. Existing staff and sleep rows with null profile or return-location fields remain readable and are not backfilled.

## Consequences

- Staff sleep uses the existing fenced Run owner, SimPy environment, sleep episodes, person-scoped events, and restart recovery path; no separate staff clock or worker is introduced.
- The sleep episode records one nullable return location for historical guest rows and a required-at-creation return location for new staff episodes. Wake restores the staff member there.
- Existing provisional fatigue ranges remain model candidates, not calibrated population values. Representative live-run and recovery evidence is still required before first-hotel acceptance.
- Voluntary staff meals remain a separate implementation slice. Break availability is not a command to stop work or eat, and this decision does not authorize forced staff meals.
