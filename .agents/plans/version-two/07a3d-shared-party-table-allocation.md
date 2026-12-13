# JIT plan: Shared-party table allocation and temporary two-top joining

- Status: implementation is in progress on a separate branch based on `main@d33f3d9`; refresh from main after this documentation promotion and reconcile this JIT before continuing. ADR-0041 accepts bounded two-top joining; implementation, focused validation, and independent review remain incomplete.
- Roadmap: Stage 7a.3d, shared cohort/table allocation prerequisite for integrated capacity study
- Base: `main@d33f3d901a2753684159a26874b10d271afa445f`
- Related: [party-aware restaurant seating](../../../docs/v2/party-aware-restaurant-seating-design.md), [meal service](../../../docs/v2/meal-service-design.md), [invariants](../../../docs/v2/simulation-invariants.md), ADR-0029, ADR-0031, ADR-0034, ADR-0039, [ADR-0041](../../../docs/decisions/0041-party-table-joining.md), table-mix study JIT `07a3d-dinner-table-mix-study.md`

## Goal

Implement and verify the smallest production behavior needed to evaluate table inventories for actual guest-party dinner demand. A guest party may share a table only through an accepted, source-linked party-meal plan and only when every seated member independently selects a meal and arrives within the declared arrival cohort window. Individual meal choices, hunger eligibility, orders and served outcomes remain individual. Accepted ADR-0041 permits a cohort of three or four to claim any two free 2-tops as one four-seat allocation only when no single table fits. No geometry or adjacency model is required. This plan describes unimplemented behavior; the controlled synthetic joining arm is not production allocator evidence.

Do not use party membership, co-location or room assignment as consent. Do not force absent or unaccepted members, split a committed cohort, let strangers share, or combine occupied tables. A cohort larger than four has no combined-two-top option. The study's synthetic single-table-only arm remains a capacity control and is not production behavior.

## Current-code evidence and design gap

- `PartyMealPlan` and `PartyMealInvitation` persist explicit opt-in membership and opening-time freeze. They do not currently control shared table allocation.
- `world/engine.py` currently claims one table token per eating activity and creates `solo-<activity_id>` claims.
- `RestaurantTableClaim` currently has one row per `(run, cohort_code)` and one active table per row. This does not represent one cohort claiming two physical tables.
- `world/services.py` releases a table claim when the meal activity tied to that claim completes. Joined tables instead need to remain reserved until every individual order in the shared cohort is served, then both claims release at one logical boundary before new same-time claims persist.
- The updated 45-case deterministic study is at `Z:/_agent-scratch/survival-simulator/dinner-table-mix-20261213/controlled-sweep-45-quiet-complete-metrics.json`, code `bbf9dfe`, script SHA-256 `838188bc7173cadf3b849b9b5d833d2402d4e31ea2477ce00582acab9a6b8daf`, output SHA-256 `3c9334d538f437b947eba02f8f47f49e4fc0120ce2f2a32160396551f88e9a13`. It supports carrying the 10-seat `(2,2,2,4)` and 12-seat `(2,2,2,2,4)` candidates against current `(2,4)` into integrated dinner comparison; it is not calibration or production allocator evidence.
- Current generated guest-party roster sizes are one to three. Triples are the only naturally seeded joining case; four-person joining is a constructed allocator/persistence fixture. Integrated evidence must report the cohort funnel and cannot establish joining if no eligible triple cohort actually joins.

## Required behavior design before implementation

1. Define the source of cohort truth: only the accepted and frozen members of one `PartyMealPlan` are eligible. At dinner, gather only those members whose own meal decision selected restaurant dining and whose eating activity reaches the service location before the bounded arrival cutoff. Anyone absent, refusing, choosing elsewhere, or arriving after cutoff stays outside and follows their own choice/queue behavior. Record the exact cutoff in scenario/JIT data; do not silently extend it to wait for the last invitee.
2. Define a stable allocation boundary and ordering for multiple cohorts and solo diners. At the boundary, release due completed table claims first, then allocate complete eligible cohorts and solos by simulated arrival time plus stable cohort/person identity. A cohort either obtains one fitting table, two free 2-tops when size is 3-4 and no one table fits, or none. No partial claim/order may persist. Resolve same-time release, arrival, service-window close and claim precedence explicitly.
3. Decide persistence shape after inspecting uniqueness and recovery constraints. Candidate: permit multiple table-claim rows per cohort using unique `(run, cohort_code, table)` and retain unique active `(run, active_table_code)`. Each individual MealRequest references exactly one physical claim while all claims share the cohort code. At cohort completion, release all its claims atomically only when all attached meal requests are served. Alternative normalized group-claim schema is acceptable only if it keeps atomic uniqueness and owner projections simpler. Add the migration and replay state needed to preserve all physical table IDs across restore/replay.
4. Keep individual food preparation and eating outcomes. Each accepted diner has one MealRequest and preparation; shared table release waits for all cohort requests to reach served. A failed/cancelled member before commit removes that member before allocation according to explicit rules; after atomic commit, do not silently split the cohort. Define what happens when the initiator withdraws after another invitee accepts but before the service opening, consistent with ADR-0039.
5. Preserve privacy: owner packets may contain only that owner's invitation/plan response and public queue facts. No other member's needs, room, travel state, private meal choice or unobserved arrival is exposed. A general population run projection may retain internal membership for engine restore but must not leak it into person detail.

## Implementation gates and falsifiable evidence

### Gate 1: Domain and persistence contract

- Add explicit shared allocation identity to the frozen engine snapshot and resulting events without treating a plan as a meal decision.
- Add durable per-table claims that support two physical claims under one cohort identity, atomic claim/release, and stable replay.
- Define deterministic allocation preference: smallest single fitting table first; otherwise, for size 3-4, the two lowest-code free 2-tops; otherwise wait/unseat. Never combine if any one table fits.
- Verify existing table scenario capacity remains the sum of immutable per-run table capacities.

### Gate 2: Boundary mechanics

- Stage member arrivals until the fixed cutoff; do not create orders before seating/commit.
- Atomically claim the full one- or two-table set and create each selected individual's order/activity/causal event in one transaction.
- Keep both joined physical tables unavailable through all party members' preparation/eating; free them together before same-time assignment.
- At cutoff/close, handle incomplete cohorts and existing half-open close/grace policy without partial seats or post-close arrival admission.

### Gate 3: Recovery and behavior review

- Demonstrate failures before fixes for any new negative/reachability test; assert the identified path, not a shared outcome from another code path.
- Cover cohorts of 1, 2, 3, 4 and 5; no accepted plan; one accepter declines; an accepted member chooses not to eat; late member; one single 4-top fit; joined two 2-tops; 2-top already occupied; same-time release/reclaim; release only after all requests served; transaction rollback; overlapping advance; restart/replay.
- Prove joined tables cannot be claimed by another cohort while occupied, and both claims release exactly once.
- Check owner-scoped invitation and queue projections do not reveal another participant's private facts.

### Gate 4: Integrated dinner study

- Only after fresh exact-head review and focused behavior coverage, run isolated dinner-only runs using current `(2,4)` control, 10-seat `(2,2,2,4)` and 12-seat `(2,2,2,2,4)` candidates. At least three paired seeds each, one fresh DB/project per run, no Runs 1-6 reuse.
- Obtain a distinct exact-run JIT and confirm d1/local inference lease before any provider calls. Keep model/provider/version settings identical across paired runs; record budgets and watchdogs.
- Stop new arrival after dinner close; apply the reviewed cohort cutoff and tail policy; let already seated work settle. Stop on stuck/double claims, inconsistent cohort membership, failed orders or unreleased claims.
- Compare party and diner counts, seat/table waits, preparation waits, cohort-fit failures, joined-table usage, table/seat occupancy, served by close/tail, post-tail completions, expiries, provider calls/fallbacks, runtime and storage. Select a candidate for a later calibration run only; do not call it calibrated from three paired seeds.

## Non-goals

No geometry, movable furniture state, table-sharing by strangers, table combining across capacities other than two free 2-tops, room service, money, food inventory, adaptive construction, or change to Run 6 / other preserved databases. No claim that this JIT passes the still-incomplete full-day Run 6 proof or completes calm-hotel acceptance.
