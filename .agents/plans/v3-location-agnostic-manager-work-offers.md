# V3 location-agnostic manager work offers

**Status:** Implementation complete for the completing PR; retain through merge
**Architecture:** ADR-0095 supersedes ADR-0078 and amends ADR-0091 and ADR-0094. The engine discovers and routes existing demand through the management work queue; a manager/deputy D1 choice does not select the task or recipient. Staff retain their own accept/decline choice. Travel, arrival revalidation and outcomes stay with each task domain.

## Scope

Make specific existing management work offers available to qualified staff anywhere in the hotel when the task post is reachable. The engine routes actual work without requiring a manager/deputy provider decision, while preserving individual accept/decline choice, scheduled duty versus voluntary help, task availability checks, physical prerequisites, and existing activity interruption rules. On-duty cooks and receptionists away from their posts can receive routed offers. Off-duty cooks can receive a voluntary offer after five minutes of unaccepted seated demand. Off-duty reception help remains voluntary when no on-duty receptionist can take real check-in work. Housekeeping retains its role-owned routed work; off-duty escalation remains deferred until a backlog/remaining-capacity policy is implemented. Do not add contact devices, new task types, or new interruption policies.

## Implementation and acceptance

- [x] Include reachable on-shift cooks away from the kitchen in manager offer choices; accepting starts the existing durable cook-return journey and preparation begins only after route, demand, and commitment revalidation.
- [x] Preserve existing direct cook behavior: idle direct cook choices remain post-bound, while an on-duty cook actively reading can accept due work and return through the existing journey.
- [x] Keep housekeeper offers location-agnostic through the existing reachable-obligation and routed-visit path.
- [x] Add a durable receptionist return journey tied to the accepted check-in and recipient response. At arrival, recheck the route, commitment, live check-in, patience, and competing service before starting reception service; otherwise record an unavailable outcome without claiming the guest.
- [x] Share deterministic saved-route and travel-duration validation between cook and receptionist return journeys while retaining their separate task and terminal handling.
- [x] Include active receptionist travel in worker due boundaries, persisted boundary settlement, active-work exclusion, and the Run projection so restart and inspection preserve the journey.
- [x] Freeze kitchen response packets from current recipient duty, exact seated demand, route and preparation state; distinguish scheduled work from voluntary help, show actual travel and preparation duration plus per-cook preparation capacity and current count, and omit accept when the task is no longer available.
- [x] Add failure-first behavioral tests for remote receptionist acceptance and travel, plus keep existing kitchen, housekeeping, voluntary, decline, and local reception tests passing.
- [x] Apply the schema migration, run the focused and broader v3 suites, check migration consistency, verify the API schema, and start a fresh Run after the migration.
- [x] Complete the earlier real-System-One dinner observation. It exercised accepted kitchen offers and consumed meals for cooks already at the kitchen; it did not exercise remote travel.
- [x] Replace production manager/deputy work-choice dispatch with deterministic engine discovery. Preserve the recipient's provider-backed response, keep independent demand domains reachable, and persist a management-queue source without inventing a human sender or physical contact action.
- [x] Persist exact seated time and wake at the 300-second unaccepted kitchen-demand boundary; schedule qualified on-duty cooks before off-duty volunteers.
- [x] Preserve location-agnostic reception dispatch and let real check-in demand reach a remote on-duty receptionist or a qualified voluntary helper when scheduled coverage is unavailable.
- [x] Prove dispatch reachability through the worker's actual no-payload resolve path, including when work in another domain is available. Prove no manager D1 packet is created, no duplicate pending task/recipient offer appears, decline keeps work available to another person, and restart does not duplicate offers or task starts.
- [x] Run focused and full v3 tests, migration consistency and API/schema checks; create and start fresh Runs after schema changes.
- [x] Complete one bounded fresh real-System-One dinner-to-breakfast observation without forcing a choice. Two seated breakfast orders were offered to on-duty cooks in the staffroom and lobby, accepted, routed to the kitchen, prepared, and consumed after the saved eating duration. A separate current-code breakfast observation also recorded both in-house guests choosing and consuming breakfast. Off-duty voluntary kitchen offers and off-duty reception help were not observed; no frequency or calibration claim follows. Export concise evidence outside the repository and retain the relevant Runs until side-chat inspection is released.
- [x] Keep off-duty housekeeping escalation deferred. A separate backlog and remaining-capacity policy is required before that offer path is implemented.

## Recovery and stop conditions

Persist the accepted choice, typed task, recipient, commitment, route, start, and arrival time. Worker reconstruction must recover each pending route from SQL. A changed route, expired or completed task, conflicting service, or changed commitment makes arrival unavailable and leaves no partial task assignment. Do not create another journey for a recipient or task already reserved. Stop for investigation if an accepted remote offer can overlap active work or if any task starts before its saved arrival boundary.

## Execution strategy

Native implementation in the main checkout branch, followed by a fresh-context read-only final review. The current changes are tightly coupled through manager offer eligibility, domain acceptance, and the worker's durable boundary settlement.
