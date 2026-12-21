# D1 staff-work option generation

## Goal

Move the staff-work option projection out of `world.rules.build_options` into `world.staff_work` while preserving the complete ordered D1 option union and all observable packet fields. `world.rules` remains the general composer and `build_packet` remains the frozen-packet owner. Staff-work owns code-authored eligibility and candidate construction; it does not own task demand, policy configuration, database loading, task/offer application, or Run advancement.

Base audited: `main@f58bb92b0788ce2ba758f41a6aa882f717880e26`.

## Current boundary and inputs

`build_options` composes options in this order: manager notice-distribution options; reception accommodation options; reception inquiry/service-wait options; optional meal-seat wait; ordinary activity options; guest notice-read; restaurant entrance-sign read; staff notice-check; the staff-work option group; guest room-visit response/access; party-meal options and the final singleton pressure deferral. Preserve this placement and the order within every group.

The staff-work group currently builds its candidates in `world/rules.py` after staff notice-check. It reads only caller-projected values:

- the current owner `PersonState`, including role, job, duty state, schedule, remaining shift, known locations and current activity/interruption state;
- the current simulation time and reachable location-code set;
- owner-visible task snapshots, including status, owner/recipient, task target, travel/service estimates, deadline/expiry, meal-demand context and rostered meal-window duty;
- direct-report projections containing identity, name, job, task codes already filtered by report knowledge/reachability/access/route/shift/deadline, and supervisor-safe duration estimates;
- pending staff-work category offers already scoped to the recipient;
- the already-computed active role-obligation flag and whether earlier groups have produced any option, used by existing duty explanations and paused-task deferral eligibility.

Do not add database reads or re-derive service-layer report eligibility in the projection. Preserve the current exact rules for job eligibility, known/reachable/access checks, reception deadlines, schedule/break fit, rostered meal duty, off-shift voluntary commitment, interruption, paused ownership, pending offer expiry, and the report's eligible-task filter.

## Intended seam

Add a pure `world.staff_work` option-projection module that accepts the explicit values above and returns an immutable ordered tuple of `StaffWorkOption` and `StaffTaskOfferOption` values. It may use typed internal input records if that makes the service boundary clearer, but it must not import `world.rules`, `world.services`, ORM models, or choice-application modules. The caller keeps the existing option list and extends it at the same point, passing whether a prior option exists so paused-task `DEFER` retains its current rule.

Move `_active_role_work_obligation` into staff-work eligibility/option ownership only if the source audit confirms a one-way dependency. Keep the existing `world.rules._active_role_work_obligation` name as a compatibility re-export because `world.services` imports and calls it directly. Do not change that service import or its database-backed context construction.

Within the extracted group preserve this order exactly: eligible concrete task actions by task code and action order; the single bounded housekeeper room-cleaning category choice; direct supervisor concrete offers in task/report iteration order; grouped room-cleaning offers by report/task-code with candidate IDs sorted; recipient responses to pending category offers by offer code and accept-before-decline action order. Preserve notice-posting's ordered intent expansion, IDs, labels, reasons, estimates, commitment fields, candidate IDs, and typed option classes.

## Observable acceptance

1. Existing general-composer and frozen-packet behavior remains the same for the complete relevant fixture set; exact ordered typed options, IDs and serialized packet data match before and after the extraction.
2. An on-shift qualified worker gets only current eligible role work and that obligation suppresses non-precedent recreation; independently eligible urgent needs and safety remain as currently implemented.
3. Off-shift work is a voluntary commitment and does not count toward coverage. Rostered meal-window duty retains its existing separate commitment behavior.
4. Ordinary task acceptance and category acceptance remain absent when the owner does not know or cannot reach the target, lacks role/job eligibility, cannot fit the shift/break/deadline, is busy and not interruptible, owns paused work, or the task state is not eligible. Preserve the distinct direct-offer rule (decline can remain available while accept is suppressed) and pending category-offer response rule. Paused owners retain the exact resume/release/defer behavior.
5. A supervisor sees offers only for direct reports and tasks allowed by the service-projected report facts. Offer duration does not expose report route length. Room-cleaning work stays one bounded category choice, with stable eligible candidate IDs and no room identity in supervisor-facing category prose.
6. Recipient offer responses remain owner-scoped, do not expose another worker's offer, and preserve the existing accept/decline constraints.
7. Existing real frozen-packet and application journeys continue to accept the typed selected option through the same downstream choice owners; the refactor does not move or alter application.

## Test audit and validation

Primary direct option coverage is in `world/test_rules.py`: staff break/shift eligibility, on-shift obligation priority, off-shift volunteering, rostered meal duty, supervisor direct/category offers, owner offer visibility, paused-owned work, knowledge/reachability suppression, role-bounded room cleaning, and no generic deferral for multiple/task choices. Preserve these as distinct contracts rather than merging them into one large assertion.

`world/test_staff_offers.py` supplies the persisted frozen-packet/application journeys: direct-report identity-only privacy, eligible housekeeper category snapshot and provider-shaped criteria, no roster leak to non-supervisors, busy recipient wait, accepted/declined/expired offers, off-shift commitment, stale shift response, same-boundary claim/offer collision and cross-supervisor rejection. These are application ownership checks and remain in place; do not move their production code.

Inspect the exact scoped test methods before editing. Do not add a test solely for extractor shape or helper invocation. If the audit finds an observable journey gap, add the narrowest assertion at the owning test layer and demonstrate that assertion fails under a targeted mutation of the behavior, then restore the implementation and verify green. If current tests already establish the required behavior, leave them unchanged and record that disposition in the owner card.

Run the focused `world.test_rules` staff-work option methods and relevant `world.test_staff_offers` packet journey tests, plus the repository's applicable static checks and `git diff --check`. Use the owner-isolated test setup only if Django test execution needs it; no provider, model, or simulation Run is needed. Obtain a fresh independent read-only review of the final exact diff before handoff.

## Scope and stop conditions

In scope: `world/rules.py`, a pure module under `world/staff_work/`, focused staff-work option tests only if a demonstrated behavior gap requires a change, and this plan.

Out of scope: generic activity/reception/notice/room-visit/party-meal option generation; `build_packet` or provider prose; ORM/service queries and report projection; task demand, policy, application, persistence, event or Run-runtime behavior; Session 2 housekeeping files; Session 1 runtime/tests; provider/model or operational Run calls.

Stop and revise the plan before source edits if the projection cannot remain one-way without importing the general composer or service layer, if preserving behavior requires changing report projection or application ownership, or if the tests reveal an unresolved product rule. Do not change a semantic rule as part of this extraction.
