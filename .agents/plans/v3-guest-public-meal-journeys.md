# V3 Guest Public Meal Journeys

**Goal:** Let a guest consider and accept a known meal opportunity from a reachable, guest-accessible public hotel location, then complete the existing durable restaurant journey from that origin.

**Architecture:** Preserve the meaning of definition 15 / ruleset v13. Add definition 16 / ruleset v14 for the public-origin behavior. Meal opportunity timing, schedule knowledge, choice ownership, restaurant service, order lifecycle and recovery remain in their current owners. A guest may start from their assigned room or a public location the guest can access; private rooms belonging to others and staff-only locations remain ineligible. The selected action rechecks schedule/window and current origin/access/route before writing an order, and the saved route determines travel duration.

**Tech stack:** Django transaction-backed v3 domain services, `DecisionPacket` choices, scenario manifest/ruleset identity, existing durable restaurant order and worker boundary recovery.

**Execution strategy:** Manual, inline implementation in this feature branch. No schema migration is expected. Add failure-first tests for lobby and lounge eligibility before implementation, then prove full journey and failure/recovery boundaries.

## Evidence and contracts

- Run 24 showed four idle guests in the lobby at their breakfast reconsideration instants and no meal packet. Source inspection attributes this follow-up result to `_guest_meal_choice_location_available`; it does not establish the unrecorded exact cause for Run 23.
- ADR-0086 currently restricts meal opportunities to the guest's room or restaurant and explicitly excludes broader restaurant access. User direction now authorizes reachable lobby/lounge origins.
- ADR-0054 requires new definitions to preserve historical Run meaning. Existing definition 15 must keep its old behavior, so the expanded behavior gets a new definition/ruleset identity.
- ADR-0073 owns saved windows, acceptance-before-close and existing travel/seating/preparation/eating lifecycle. ADR-0060 owns durable choice and activity recovery. Existing guest knowledge remains owner-scoped.

## Observable acceptance

1. A current definition-16 guest who knows the saved schedule and is otherwise eligible can receive the normal meal opportunity while in the lobby or lounge. Definition-15 retains its former location restriction.
2. An eligible choice can start a standard meal from either public origin. The order persists the route and actual arrival deadline; the guest remains at origin during travel, reaches the restaurant at that deadline, and continues through existing seating, preparation and eating behavior.
3. A frozen choice fails without creating an order if its schedule/window is no longer valid, the guest loses access to the current origin, or no route to the restaurant remains. Private/other guest rooms and staff-only spaces never become valid origins for a guest.
4. A decline remains durable and suppresses another early opportunity for the same service window after SQL reconstruction; a later window remains independent.
5. Service-close boundaries, activities, sleep, guest knowledge privacy, older definition behavior, and existing staff meal journeys remain intact.

## Implementation tasks

### 1. Establish versioned definition and acceptance tests

- Add failing tests for lobby and lounge meal opportunity packet eligibility under definition 16, with schedule knowledge and existing activity gates controlled explicitly.
- Add a companion test that definition 15 preserves the former location boundary.
- Introduce first-hotel definition 16 and ruleset v14 as the current setup default, while retaining definition/ruleset 15/v13 as historical identities. Extend only shared capabilities that need to recognize definition 16 (meal windows, arrivals, hydration, thirst and check-in) without changing their behavior.
- Update the ADR index, roadmap and accepted meal-opportunity decision to state the public-origin boundary and versioning.

### 2. Implement origin and route admission

- Add a meal-opportunity-specific guest origin predicate that accepts the assigned room or a guest-accessible public location with a usable route to the restaurant. Keep the existing hunger-only location gate for earlier definitions.
- Use the new predicate for definition-16 opportunity generation, option assembly, acceptance-time validation, and `begin_restaurant_journey` admission. Keep route/access rules in the restaurant domain and use the existing shared shortest-route implementation.
- Preserve route, travel deadline, source location event, service window and existing order idempotence/recovery contracts.

### 3. Prove complete journeys and boundaries

- Add a falsifiable lobby and lounge journey test covering accepted choice, persisted path/time, movement only at arrival, and the existing meal completion lifecycle.
- Add rejection tests for private/role-restricted origins, lost access or route at acceptance, and closing-window staleness, proving no order is written.
- Verify durable decline and window suppression after reconstructing the Run from SQL.
- Run focused guest-meal-opportunity and adjacent restaurant tests first, then the repository-required checks via the normal PR workflow. Do not add committed test-result receipts.

## Review focus

- Definition 15 behavior is unchanged, and current setup resolves to definition 16 / v14.
- Opportunity and execution validate the same owner-known schedule and physical feasibility. A route is not inferred from being in a public place; it is actually computed and persisted.
- Guests cannot use another guest's private room or staff-only space as a meal origin.
- Travel, table allocation, close-before-seating, preparation, eating, effects and replay use existing restaurant mechanics.

## Stop conditions

- Stop if the v3 first-hotel topology has no ordinary open route from lobby/lounge to restaurant; do not add a connection solely to make the test pass.
- Stop if preserving older definitions requires a schema or replay reinterpretation beyond the new scenario/ruleset identity; reassess the smallest versioned seam.
- Stop if a public location's guest access is ambiguous in the declared scenario; clarify its typed offering/access contract before broadening eligibility.
