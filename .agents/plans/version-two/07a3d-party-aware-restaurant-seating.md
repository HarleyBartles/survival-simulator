# Plan 07a.3d: Party-aware restaurant seating

- Status: Gates A and B merged; Gate C waiting work is next
- Gate B base: `main` / `origin/main` at `ad531da36756bf29556dda0f50789740b4626c44` (Gate A PR #99 merge); Gate B merged in PR #101 at `3d7d94088599f3caba53f93d6700573736e5ce41`
- Roadmap: Stage 7a.3d
- Related design: [party-aware restaurant seating](../../../docs/v2/party-aware-restaurant-seating-design.md)
- Related contracts: [simulation invariants](../../../docs/v2/simulation-invariants.md), [meal-service design](../../../docs/v2/meal-service-design.md), ADR-0029, ADR-0031, ADR-0034 and [ADR-0039](../../../docs/decisions/0039-explicit-party-meal-invitations.md)
- Gate B branch: `codex/party-meal-invitations` (merged through PR #101). Gate C must use a fresh branch/worktree from current main, at least `main@3d7d940` as of this closeout, after refreshing remote state.

## Goal and limits

Model durable restaurant tables with different seat capacities, preserve the current engine-owned meal/order boundary, and let people from one party dine together only under an explicit, owner-respecting coordination rule. Compare a controlled four-seat baseline with candidate table inventories for the current generated 89 guests and 11 staff. The chosen run inventory must come from measured demand and turnover, not a guest-to-seat multiplier.

Keep table capacity separate from room occupancy, kitchen preparation slots, table service and personal meal choice. Do not add table sharing between strangers, table combining, non-eating companions, room service, money, food inventory, adaptive construction, an 800-guest scenario, or generalized family/social coordination.

## Selected party-plan policy

The user selected explicit opt-in invitations with each invited member accepting or declining. Implementation must not use `party_code` as consent or silently let one person's choice make a meal decision for another.

An eligible guest may propose a shared meal at a pre-opening planning boundary for the next known meal window, based on their own intention to dine and sourced hotel schedule information. The proposal sends a time-bounded invitation to known members of their generated guest party; it does not begin travel, create an eating activity/order, satisfy hunger, or reserve a table. Each recipient sees only their own invitation at their next naturally eligible frozen decision boundary before opening and accepts or declines there. No response before opening expires that invitee's invitation. A person with no eligible response boundary before opening is omitted without revealing their private state to the initiator. A response applies only to the current pending invitation at that owner's frozen boundary; duplicate, stale or replayed answers cannot reopen an expired/cancelled invitation. Acceptance establishes shared intent only. At or after opening, each accepted member still makes their own eligible meal choice and travels independently. Only members of the accepted plan who arrive by the defined cohort cutoff can be allocated one fitting table atomically.

The initiator's proposal expresses their own wish to invite; it does not select another person's meal. A recipient's acceptance only records intended company and timing. The recipient still chooses whether to pursue an eligible restaurant activity when the planned window opens. A refusal closes only that recipient's invitation. If fewer members accept, the remaining group proceeds only with its actual participants. If the initiator no longer pursues the meal, no invitee is forced to attend. Invitations, responses, expiry, meal choices and any table allocation retain separate causal records. The durable interaction and table boundaries are accepted in ADR-0039; this plan and implementation must remain aligned with it.

## Implementation sequence

1. Gate B's base was `main@ad531da`; Accommodation PR #98 and Gate A PR #99 were merged then. Gate B added migration `world/0043_party_meal_invitations.py` after `world/0042_active_restaurant_table_claim_key.py` and merged in PR #101 at `main@3d7d940`. Before Gate C, refresh remote state and start a new branch/worktree from current main. Preserve the isolated character-writing run/database and its scratch evidence.
2. Implement and validate ADR-0039, keeping service-window/order boundaries in ADR-0029/0031/0034 unless implementation establishes a durable amendment.
3. Define a validated, immutable per-run table inventory with stable table IDs and positive seat capacities. Derive restaurant dining seats from that inventory; retain room occupancy as its own value. Keep the four-seat historical control available for matched comparisons. The current evaluation candidate is one 2-top plus one 4-top (six places), explicitly uncalibrated and subject to Gate E comparisons.
4. Replace the seat-only resource allocation with deterministic table allocation: one party cohort per table, no splitting, no stranger-sharing, smallest-fitting available table, stable table tie-breaks. Cohort order uses simulated arrival time and stable party identity, never database row/callback order. Commit table claim, every accepted individual order, activities and causal events atomically.
5. Preserve each person's own hunger eligibility, selected restaurant activity, meal order and outcome. Party plans convey timing/company only. A partially unavailable or refusing party member cannot have their choice silently made by another member. Define cancellation and cohort dissolution before committing a shared table claim.
6. Bind each response to its current owner, source invitation, pending status, expiry and frozen state revision. Prove an ineligible or stale response cannot create a plan or be delivered after the recipient has left the eligible interaction state; overlapping advances, restart and replay must not duplicate invitations, responses, wakeups or table claims.
7. Add public queue observations and estimates only from supported visible facts (for example occupied/free tables and a published typical turnover range). Persist estimate value, source and observation time separately from actual wait. Exclude hidden kitchen backlog, private needs and other diner identities. A return-later option must have an explicit reconsideration time and cannot promise a table.
8. Model informed pre-opening arrival without creating an order or table claim before opening. The schedule information must be available through a sourced hotel-information path, not hidden global truth. At window close, reject new arrivals. Evaluate finite grace tails (at least 30 and 60 minutes, with 15 minutes as a lower bound if useful); admit only pre-close queue claims, and expire any still-unseated cohort at the tail deadline. Already seated orders continue. Keep close/release/claim precedence explicit and replayable.
9. Align the no-Jev bootstrap to the selected individual/cohort meanings with isolated seeded variation and complete causal histories before the 18:00 handoff. Do not force party meals or a fixed dinner fraction.
10. Compare controlled table mixes with identical scripted arrivals first, then paired seeded 100-person runs. Report per-window attempts, party sizes/plans/refusals, arrival curves, peak simultaneous demand, queue and kitchen waits separately, table/seat utilization, stranded capacity, estimate error, close/grace admissions, served-by-close, tail completion, provider calls, runtime and serialized storage. Keep 7a.3c runs as historical controls; do not rewrite their configuration.
11. Update the feature map from code and observed evidence, the Stage 7a.3d roadmap row, the meal-service/party designs, the ADR index if needed, and this plan. Keep numeric capacity claims bounded to the measured scenario and seeds.

## Files and seams to inspect/update

### Implementation gates

The numbered sequence above is grouped into independently reviewable gates, not one combined behavior change:

- **A - Tables:** immutable typed per-run inventory; smallest-fit deterministic solo-cohort allocation; durable table claims through meal completion; release separate from room departure; restart/replay and overlapping claim proof. Current evaluation inventory is one 2-top and one 4-top (six places), not a calibrated default.
- **B - Invitations:** durable source-linked invitation, response and plan states; pre-opening proposal and schedule source; owner-eligible response boundary; explicit accept/decline, expiry at service opening, cancellation and frozen accepted membership. Shared table consent requires an accepted plan; co-arrival, room assignment, and party membership never imply consent. Each member independently chooses a meal. No passive wakeups.
- **C - Waiting:** estimate only from own observed place, visible table availability and a published typical-turnover range; store source/time/value separately from actual wait. No hidden kitchen backlog or other diner identities. Return intent has a specific reconsideration time and no capacity promise.
- **D - Window edges:** informed pre-open entrance wait without order/table claim. The candidate cohort window is 300 simulated seconds from service opening, or earliest arrival if nobody is present at opening; accepted membership freezes at opening, while only independently chosen members present by cutoff join allocation. Admit complete pre-close cohorts only during a bounded tail; define explicit close/release/claim phase order; no new arrivals during grace.
- **E - Bootstrap and calibration:** seeded individual choices and accepted cohorts; controlled matched arrival profiles before integrated paired seeds; retain 7a.3c controls and report queue and kitchen waits separately.

Do not start a later gate until the prior gate has fresh review and required behavior evidence. The pre-open cohort cutoff is clamped to service opening; accepted membership freezes at opening, but absent accepters do not block the present cohort. Before each related behavior is implemented, resolve its exact eligibility predicate, event uniqueness key and owner-visible source against current v2 contracts.

- Typed scenario and persistence: `world/codex.py`, `world/scenario.py`, `world/scenario_contract.py`, `world/models.py`, and a new migration.
- Eligibility and same-time mechanics: `world/rules.py`, `world/decision.py`, `world/engine.py`, `world/bootstrap.py`.
- Atomic persistence and owner projections: `world/services.py`, `world/views.py`, `frontend/src/App.jsx`.
- Behavior coverage: existing engine, service, API, bootstrap and recovery tests. Add only tests that demonstrate a real behavior gap, and mutation-prove new negative/reachability cases before restoring the behavior.
- Product records: party seating design, meal-service design, roadmap, feature map, ADR and ADR index when a durable decision is made.

## Gate B implementation contract and verification

Gate B completed in PR #101 at `3d7d940`, from reviewed head `9051bb6`. The independent exact-head review passed. Focused in-memory SQLite validation passed 79 party-plan/rules tests; compilation, migration autodetection and base-range whitespace checks passed. GitHub reported no hosted checks, and MySQL-backed migration/API validation was unavailable. Same-boundary duplicate proposals and cancellation/response conflicts resolve deterministically and have focused behavior tests. No table cohort or wait behavior is claimed by this gate.

Implement only the invitation lifecycle and owner-scoped knowledge needed to make invitations legitimate. Do not implement group seating/allocation in this gate. Persist at most one plan for a party and named meal window, one invitation per addressed guest, and separate per-recipient response state. The initiator's plan creation is their own consent; invitees independently accept or decline, and an accepter may withdraw at a later eligible decision boundary before opening. Pending invitations are visible only to their recipient at an already scheduled eligible decision boundary before service opening. Creating or receiving an invitation must not enqueue a decision, interrupt an activity, or reveal another recipient's state. At service opening, unanswered invitations expire and accepted membership becomes immutable. Cancellation before opening closes pending invitations and the accepted plan; stale, repeated, cross-owner, post-opening and replayed answers cannot mutate it. If two members propose the same party/window in one frozen boundary, the stable `person_id` order selects the plan initiator and each later proposal is recorded as superseded. If cancellation and an invitee's response share a boundary, cancellation takes precedence when applied first and the response is recorded as superseded; neither conflict can roll back the whole boundary.

Party roster eligibility must be supported by a persisted owner-scoped source event/evidence generated by the scenario's explicit check-in/party introduction, not by reading `Person.party_code` as knowledge. Keep schedule source and meal-window identity explicit in the plan/event. Do not claim the 300-second arrival cohort is implemented by Gate B.

Focused behavior cases: valid proposal only for the next known window; unrelated or unknown roster members are not addressable; recipient gets only their own pending invitation; decision collection creates no passive wakeup; accept, decline and withdrawal are owner-bound and source-linked; no-response expiration happens exactly at opening; accepted plan membership freezes at opening; cancellation and overlap/retry are idempotent, including same-boundary duplicate proposals and cancellation/response conflicts; process reconstruction preserves state; no table claim/order/activity is created by plan or response. For each new negative/reachability test, mutation-disable the specific guard/branch, confirm the test fails for that reason, then restore it. Add migrations and check migration autodetection; run focused API/service/recovery suites, compile checks and base-range whitespace checks.

## Exit gates

- Party-plan policy is explicit and preserves individual choice, source provenance, privacy, frozen decisions, concurrency/idempotency, recovery and replay.
- Two- and four-top allocation passes smallest-fit, atomic cohort, no-split/no-stranger, reversed-order and exact-tie cases; no table is claimed before opening or after the tail.
- Public wait estimates are distinguishable from actual waits and do not reveal hidden state. Wait/return alternatives are grounded and expire deterministically.
- Bootstrap and live boundaries agree; multiple fixed seeds show both occupied and quiet periods without quota injection.
- Controlled and integrated capacity evidence supports a concrete configured inventory. Report every run's exact endpoint and limitations.
- Fresh exact-head independent review and required PR checks are green before merge to `main`.

## Integration and custody

- Accommodation PR #98 merged to `main` at `19f8379`; its models, services, engine, migrations and roadmap updates are now included in main. Gate A PR #99 merged at `ad531da`; Gate B migration 0043 extends its table-claim migration 0042.
- The Character Language spike's adapter, scratch outputs, isolated MySQL database/container and run export remain outside this branch under the recorded custody boundary. Its post-cutover report recommends no writer or engine integration.
