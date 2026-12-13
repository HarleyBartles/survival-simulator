# Party-aware restaurant seating design

Status: Stage 7a.3d Gates A and B merged to `main@3d7d940` (PR #99 and PR #101). Gate C waiting work is next. The user selected opt-in invitations with individual acceptance or refusal on 12 December 2026; see accepted [ADR-0039](../decisions/0039-explicit-party-meal-invitations.md). The current just-in-time implementation plan is in `.agents/plans/version-two/07a3d-party-aware-restaurant-seating.md`. Code uses a 2-top plus 4-top inventory as a six-seat evaluation control, not a calibrated production capacity. The user-directed dinner-only table-mix spike is underway; its controlled study suggests 10- and 12-seat candidates but does not calibrate capacity. The full-day Run 6 proof remains paused/incomplete and is not waived. Gate B implements source-linked plans and invitation lifecycles only; shared table cohorts and temporary two-top joining remain incomplete. See the [dinner table-mix study JIT](../../.agents/plans/version-two/07a3d-dinner-table-mix-study.md) and [shared-party allocation JIT](../../.agents/plans/version-two/07a3d-shared-party-table-allocation.md).

## Purpose

The current restaurant has four meal seats and no table model. A seat is currently claimed by one diner, so two couples can consume the entire modeled restaurant. This slice should model a modest dining room in which tables, rather than isolated seats, are allocated to guest parties. It should also make party meal attendance and arrival coherent without turning shared room assignment into an automatic shared intention. Capacity should serve a time-varying service rhythm, not satisfy a static seats-to-guests ratio. The restaurant should sometimes be full and sometimes quiet as a result of its configured inventory and arrivals; do not force either a permanent queue or permanent availability.

The design must distinguish four related facts:

- a guest party is a social grouping generated for the stay;
- an individual has their own hunger, schedule, activity, knowledge and choice;
- a party may form an explicit plan to dine together or choose independent meal times;
- a physical table is a scarce facility with a fixed number of seats, claimed and released by engine rules.

Party membership alone must not create a meal order, make members hungry, reveal another person's private needs, or guarantee consent to dine together.

## Proposed first-slice rules

1. **Tables are typed scenario resources.** A table has a stable identifier and a seat capacity. Restaurant physical occupancy remains separate from dining-table capacity. Total restaurant seats are derived from the configured tables, not maintained as a second independent number.
2. **One dining party per table.** Do not share a table between strangers by default. Do not split a party across tables in this slice. If there is no available table large enough, the eligible group waits under the existing purposeful seating-wait rules or chooses another feasible activity before seating.
3. **Use the smallest fitting table.** Prefer the smallest currently available table that can seat the arriving dining group; resolve equal choices with a stable table ordering. This avoids occupying a four-top for a group that fits at a two-top when both are free.
4. **Allocate a party atomically.** A shared table requires an accepted shared meal plan. Party membership, room assignment, and simultaneous arrival alone do not establish consent to dine together. A person without an accepted plan is a solo cohort for this slice. The initiator proposes at a pre-opening planning choice; each eligible recipient sees their own invitation at their next naturally eligible frozen decision boundary and can accept or decline. No passive wakeup or interruption is created. No response by opening expires that recipient's invitation. The initiator's proposal is their own opt-in. Only accepted members who later choose to attend are included. No member is seated while cohort allocation is partially committed.
5. **Preserve individual demand and agency.** The shared plan controls intended company and timing, not the need effect. Only members who are eligible and choose to eat create orders. If an accepter does not independently choose or reach the restaurant by the plan cutoff, that member is absent; the remaining present members may proceed together only if they fit a table. The initial design should not add a non-eating companion who holds a seat.
6. **Separate shared and independent timing.** An accepted plan names one service window and a shared arrival window, not an exact timestamp. The first-slice window is 300 simulated seconds beginning at service opening, or at the earliest independently selected restaurant arrival if no accepted participant is present at opening. Pre-open arrivals may wait at the entrance, but cannot freeze a cohort or trigger assignment before opening. At opening accepted membership freezes; an accepter who has not independently selected the meal is absent from that cohort. At the cutoff freeze the present participants and allocate one table or none. A late participant cannot join an occupied table. Order cohorts by earliest recorded arrival, then stable plan ID; solo diners use stable guest ID as tie-break. Never infer a plan from coincident arrivals. The 300-second candidate is explicit and testable; controlled arrival evidence must report its effects.
7. **Model the opening rush.** Checked-in guests know meal times from ordinary hotel information (such as check-in material or a posted schedule); the exact schedule is not hidden global state. A hungry guest or party may choose to arrive shortly before a window opens and wait purposefully at the restaurant entrance. This uses the corridor/entrance location, not a table or a restaurant seat; no order exists before a table is claimed. At opening, gather waiting arrivals and assign tables by recorded arrival chronology, with stable party/table tie-breaks. People may choose not to wait and pursue another eligible activity.
8. **Define a bounded closing tail.** The advertised close stops new arrivals. Complete cohorts that arrived before close remain eligible for assignment and atomic order creation during a finite grace tail; already seated orders continue beyond the tail. At the tail deadline, any still-unseated cohort expires for each owner and can reconsider. Compare at least 30- and 60-minute tails (15 minutes may be a useful lower bound), reporting orders admitted during grace separately from food-preparation/eating completion spill. Do not let late arrivals enter during grace.
9. **Keep table occupancy coherent.** Table claims last until all assigned diners complete eating. This dining resource is separate from room occupancy, which continues until actual departure under ADR-0029. Release the table claim atomically after the last cohort member completes their meal.
10. **Bootstrap the same broad behavior.** Seeded no-Jev bootstrap should produce varied shared-meal and separate-meal histories before 18:00, using the same party/cohort and table eligibility meanings in broad strokes. It should not send a static fraction of parties to dinner or force every member to share a meal.

The arrival profile should include a rush at opening, a variable mix of busy and quiet intervals during the window, and no new arrivals during the closing tail. Use repeatable scripted profiles for capacity comparison, then observe natural seeded arrivals in integrated runs. A decision to arrive early must be grounded in the person's meal eligibility, known meal schedule and current situation; the engine carries the purposeful wait until opening or the person's own reconsideration condition. Do not inject a fixed opening rush by teleporting guests or giving them omniscient queue information. Meal-period meal plans and arrivals should make it possible for the dining room to fill naturally, while still allowing quiet spells.

## Party plan and decision boundary

The selected policy is an explicit, opt-in invitation with a separate acceptance or refusal from every invited member. One guest's choice may express that guest's own interest in dining together and send invitations; it cannot choose another person's meal, create another person's order, reserve a table, satisfy hunger, or guarantee that they attend. Invitation and response are durable, attributable facts distinct from individual meal choices and table claims.

The implementation must preserve these boundaries:

- Initiation is a pre-opening planning choice for the next known service window, grounded in the person's own intention to dine and sourced hotel schedule information. It does not start travel, create an eating activity or order, or make the person attend. A plan cannot target a later day or meal period.
- Invitations go only to party members the initiator is known to share a party with. A `party_code` alone is not proof of consent or personal knowledge; suppress the option if an owner-scoped basis for knowing the party roster is absent.
- Each invitee receives only their own invitation and the task facts needed to answer. The initiator is not told about an invitee's private hunger, health, current activity or location. Unavailable people are omitted without exposing the reason.
- The initiator's proposal records their own wish to coordinate and is their opt-in; no second initiator acceptance is required. Each invitee sees only their pending invitation at their next naturally eligible frozen decision boundary before the service window opens, with accept and decline as explicit choices. The invitation does not passively wake a person or force a boundary. If no eligible response boundary occurs before opening, the invitation expires as unanswered.
- Acceptance establishes an intended shared meal in the named service window. It does not create a restaurant activity or order. At or after opening, every accepted participant still chooses independently whether to travel and eat.
- A recipient may refuse. A participant who later changes their mind may leave the plan through their own decision. The initiator may cancel; cancellation and its source are delivered only to affected participants. Invitations, responses, cancellation and expiry remain separately inspectable.
- A response applies only to the current pending invitation at the recipient's frozen state revision. Duplicate, stale or replayed answers cannot reopen an expired or cancelled invitation, nor deliver a response after the recipient has left the eligible interaction state.
- Overlapping advances must not create duplicate invitations, responses, owner wakeups or table claims. A timeout releases all scoped interaction state atomically, and one boundary cannot commit both a timeout and a late acceptance.
- Pending invitations expire at the selected window's opening, when accepted membership freezes. Acceptance, refusal, cancellation or expiry never overrides an individual's eligibility, need pressure, competing activity, access or choice.
- Only participants who accepted the same plan, independently choose the restaurant and arrive by the plan cutoff are allocated together. Allocate the cohort atomically to one fitting table. Never add a later arrival to an occupied table or split the cohort across tables. If a member declines, cancels or misses the cutoff, the remaining present participants may form the cohort only if they still fit one table.

This is a narrow interaction for coordinating one current-window meal, not a generalized family or social-planning system. Same-time arrivals without a shared plan remain separate solo cohorts even if each independently chose the restaurant. Do not infer attendance or consent from room assignment, party roster or coincident arrival. Preserve the source-linked party roster and owner-scoped invitation/response evidence for replay and later explanation.

## Capacity calibration

Do not scale seat count using an arbitrary guests-per-seat multiplier, nor provide one table per party. Configure a fixed dining-room table inventory for a run based on the hotel's designed guest capacity and measured meal demand. The current 100-person scenario actually generates 89 guests and 11 staff; use that roster and the completed 7a.3c runs to estimate, by meal window:

- distinct diners and parties who attempt meals;
- party-size distribution and the number of parties with a valid shared plan;
- early arrivals before open, arrival rate and peak simultaneous demand;
- time waiting for a table, including time seated while food is prepared and eaten;
- table occupancy and turnover, unfilled places stranded by party-sized tables, requests served by close and post-close tail.

Compare a small 2-top/4-top mix with at least one alternative mix and a larger total inventory. Treat the user's suggested two- and four-seat tables as the leading candidate shape, not a calibrated mix. Keep 7a.3c's four-seat venue as the historical experiment control; do not change it in place or use it to claim the proposed restaurant is adequate. Choose a concrete inventory only after controlled fixtures and several integrated seeds show the trade-off between queueing and unused capacity. The candidate should handle the opening rush while preserving plausible later busy and quiet periods and a bounded closing tail, rather than eliminating every wait or keeping every table occupied all day.

For future hotel sizes such as 800 guests, capacity is a scenario/facility configuration derived from guest capacity, service windows, participation, arrival profile and table-turnover targets. It is not automatically re-sized during a run. Record the sizing rule and its inputs so two runs with the same scenario and seed are reproducible. Stage 8e remains responsible for broader hotel capacity and staffing scale; 7a.3d proves only the restaurant policy at the current 89-guest scale.

## Queue estimates and guest choices

A full restaurant should give a waiting guest a useful, honest estimate and a choice. The estimate is not the actual future wait: base it only on observable facts such as the guest's own place in the line, visible occupied/free tables and a public or staff-provided typical table-turnover range. Do not reveal the kitchen's hidden pending orders, other guests' needs, or a precise internal prediction. Record estimate value/range, source, and observation time separately from actual elapsed wait so the estimate can be inspected and evaluated.

When a meaningful alternative exists, offer the owner choices such as continue waiting, leave with a purposeful intention to return while the service or grace period remains, or pursue another currently feasible activity. A return plan must include when to reconsider and cannot guarantee a table. If a later food source such as room service or a hotel shop is actually available and known to that guest, it can become another grounded option; do not offer those absent capabilities now. Choosing a non-food activity must not be described as satisfying hunger. The existing patience and cancellation mechanics can support wait/leave behavior, but the person needs enough information to understand why staying or returning might work. Passive queue changes do not wake other guests.

## Ordering, conflicts and recovery

- Resolve same-boundary close, arrival, table release and table claim in named deterministic phases. A table freed at the same time as a new arrival is either available or unavailable according to one explicit phase ordering; preserve that rule on restart and playback.
- Gather arrivals by party/cohort before allocation. Stable ordering must use simulated arrival time and stable party/table IDs, not activity creation order or database row order.
- A shared party wait must not create separate duplicate resource requests for each member. Persist group/cohort identity and owner-specific wait status; a member's independent choice or timeout must update group allocation safely.
- Save the party plan/acceptance state, table claim, member orders, activities, events and causal links atomically. A crash cannot leave a partially seated group or duplicate orders.
- At advertised close, reject new arrivals but retain only pre-close queue claims through the configured grace tail. At tail expiry, no unseated member receives an order. For a party partly arrived, follow the explicit cohort policy atomically or leave it unseated and have members reconsider; never silently split it.
- Preserve owner-specific knowledge: do not expose other parties, private hunger, or actual queue details unless observed under the existing queue rules.

## Validation and evidence

Before implementation, the JIT plan should include focused cases that can distinguish correct behavior from a seat-only implementation:

- one person uses a 2-top when available and a 4-top is retained for a group that needs it;
- a party of two and a party of three each claim one fitting table, with no stranger-sharing or party splitting;
- people may arrive and wait before opening without claiming seats or creating orders; opening releases queued cohorts in stable order;
- a rush at opening, quieter intervals later and arrivals during the window produce expected seat and kitchen waits; there are both occupied and quiet periods across seeds;
- a waiting guest sees an estimate based on public/observed inputs, and that estimate is distinguishable from actual wait and hidden kitchen state;
- a guest can choose to wait, return later during a known service/grace period, or take another currently eligible activity; the return intent expires or is reconsidered deterministically;
- post-close grace admits only groups queued before close; groups still unseated at the tail deadline expire while already seated orders continue;
- an explicit shared plan groups simultaneous arrivals; independent/separate timing does not merge diners;
- reversed callback/creation order gives the same allocation and no partial group;
- no fitting table creates a purposeful wait, not an oversized/invalid allocation;
- same-time table release, party arrival and half-open window close obey documented precedence;
- all members' orders and table occupancy survive boundary reconstruction, interruption where allowed, process restart and recorded-choice replay;
- bootstrap uses the same party/table rules with seeded variation and a varied 18:00 handoff.

Run controlled table-mix comparisons with identical party arrivals first, then paired-seed integrated runs with the current 89-guest roster. Report party and individual outcomes separately: early and in-window arrivals, group/separate choices, refusals/unavailable members, table utilization, seats used, wait distribution, meals admitted before close versus during grace, served-by-close, post-close admissions, final tail, estimate error and wait-choice outcomes, occupancy duration, order throughput, provider calls, runtime and serialized storage. Inspect several party traces. Do not declare a capacity adequate merely because all daily requests eventually finish; show whether service finishes within plausible windows and whether waiters remain stranded.

## Explicitly out of scope

No table-sharing by strangers, table combining, non-eating companions, waiter or food-delivery journey, room service, money, ingredients, inventory, adaptive in-run construction, 800-guest acceptance or generalized family/social system. If evidence shows one is needed for the calm-hotel cutover gate, add a finite prerequisite rather than quietly expanding this slice.
