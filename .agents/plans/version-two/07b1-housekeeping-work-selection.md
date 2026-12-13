# JIT Plan: 7b.1 Housekeeping Work Selection

Status: implementation and independent exact-tree review passed; draft PR preparation
Base: `main@8a70f446480253bd459ff4a5a9d1a419f63a307f`

Scope: bounded work-category choices for housekeeping, with engine-side target selection after acceptance.

## Evidence and reason for this slice

The preserved Run 5 diagnostic stopped at simulated Day 2 09:00 before provider calls. Its guard found 53 `StaffWorkOption` room-cleaning choices in the housekeeper packet and 53 room-specific `StaffTaskOfferOption` choices in the manager packet. Both requests had zero provider attempts. This is a choice-space expansion and provider-boundary issue, not evidence that either person repeated a decision or that the engine applied a no-op.

The existing roadmap already commits Stage 7b.1 before calm-hotel acceptance: choose whether to undertake cleaning, then atomically claim a concrete eligible room in stable reachable-room order. The Run 5 observation supplies a current reproduction and supports pulling the just-in-time plan forward; it does not establish realistic demand or population behavior.

The separate Run 2 exact-repeat pathology was fixed in PR #104. Run 5 did not show same-owner/same-time exact repeats through the guard stop. The work here must not conflate a large valid option set with a repeated no-progress decision. Preserve the exact-repeat diagnostic and its existing semantics.

## Intended behavior

1. A housekeeper's packet summarizes eligible, due room-cleaning work as a typed work-category choice (plus any existing legitimate action such as resuming or releasing owned work). It does not contain one option per room.
2. A supervisor can choose a specific eligible direct report and offer the work category. The manager packet does not expand each room into a separate offer. The recipient sees the offered category and can accept or decline under the existing consent and offer-expiry contract.
3. The frozen category choice retains an engine-only list of the concrete due task IDs that established its eligibility; this list is not rendered into the provider request. On acceptance, the engine revalidates the worker role, duty or voluntary commitment, route, knowledge, physical access, room occupancy/consent, task ownership and current status against that frozen candidate set. It deterministically selects the next eligible room using the roadmap's stable reachable-room ordering and claims it atomically. If no room remains eligible, it records the existing causal conflict/review outcome without starting cleaning.
4. A selected room remains a concrete task with existing consent request, unknown-occupancy handling, timed cleaning, interruption, completion, cancellation, causal-event and replay behavior. Do not expose a guest's occupancy or private knowledge to the supervisor or worker before modeled observation.
5. Concurrent workers cannot claim the same room. Each accepted work choice binds to one concrete task in the same transaction that records the choice outcome. Replaying the saved decision does not select a second room.

## Category offer lifecycle

The existing `StaffTaskOfferOption` cannot simply be made category-level: it represents a durable offer of one concrete task, reserves that task, and names its target room. Preserve that existing contract for all other work. For room cleaning, add a distinct durable category offer with these semantics:

- One active offer per run, recipient and work category. Only an on-shift direct supervisor may create it, and only when at least one category candidate is eligible for that direct report in the frozen state.
- Persist a stable offer ID, work category, offerer, recipient, creation time, finite expiry, frozen candidate task IDs and causal decision. The provider sees the category, direct report and bounded estimate, not candidate room identities or private room occupancy.
- Creating an offer does not reserve any room task. Recipient acceptance or decline is explicit. At acceptance, lock the offer and candidate task rows, discard tasks that are now stale/ineligible, and atomically claim the first eligible target ordered by target location code then task code. A competing ordinary claim may win before acceptance; that produces one recorded unavailable outcome and closes the offer rather than retrying unchanged.
- Expiry is fixed at creation to the earlier of the category's review interval and the finite work-occurrence horizon. Acceptance revalidates current status, shift, route, access, candidate snapshot and room-visit protocol. A new task created after the offer snapshot is not silently added.
- Multiple offers to one recipient/category are prevented by the active-offer uniqueness rule. Different recipients may have overlapping candidate sets; atomic claim ensures only one receives each room task. Decline, expiry, stale acceptance, replay and recovery close/reuse the same offer ID and cannot create a second claim.
- Decline and expiry set a category cooldown for both offerer and recipient, bounded by the existing work review interval and candidate occurrence horizon, so closing an offer does not immediately recreate it. A new manager offer and direct worker category choice respect the applicable person/category cooldown.
- At an exact tie between concrete task expiry and category-offer expiry, process task expiry first, then close the category offer. If an acceptance is stale or no candidate remains, record a causal `unavailable` resolution and apply the rest of the boundary; do not throw an exception that rolls back unrelated answered decisions.

This is a new persisted contract and requires a migration and ADR amendment or successor. If the source audit finds a simpler representation already supported by the schema that preserves all these invariants, document the evidence and revise this section before coding.

## Boundaries and unresolved design points

- Keep room cleaning scoped; do not collapse all staff work into a generalized action framework or change kitchen, reception, notice posting, meals or party seating.
- Preserve the existing recipient's explicit accept/decline response. The manager's category-level offer does not accept work on the recipient's behalf.
- Audit the actual occupancy/consent facts available at offer time and claim time. A work-category offer may be shown only when at least one task is eligible for that recipient, but private occupancy must not be included in the offer or its explanation.
- Inspect the same-boundary head-chef offer race from Run 5 separately. Do not broaden this change to decision ordering unless code evidence proves it is required for atomic category claim correctness. If separate, record it as follow-up with its current reproduced facts.

## Required source audit

- `world/rules.py`: per-task worker choices, supervisor offer choices, eligibility and packet assembly.
- `world/codex.py` and `world/decision.py`: typed option contracts, frozen packet serialization and provider-visible option rendering.
- `world/services.py`: decision freezing, offer application, worker acceptance, task claim transaction, room visits, task creation and replay/recovery.
- Existing tests for housekeeping, supervisor offers, occupancy consent, packet size, simultaneous task claims, restart/replay, and room task ordering.
- `docs/v2/simulation-invariants.md`, ADR-0010, ADR-0015 and ADR-0030 remain governing constraints.

## Validation plan

Before implementation, write intended-invariant tests with at least 53 eligible room tasks: the worker receives one bounded work-category choice and the manager receives bounded direct-report/category offers, independent of room count. Run them against current code and demonstrate that they fail because current provider-bound options grow per room. Do not use a passing old-behavior reproduction as the failure-first test, and do not use a source-text or exact-code-shape assertion.

After implementation, use falsifiable behavior coverage to establish:

- Room count does not increase the count of housekeeping work-category choices or manager category offers.
- The same accepted frozen choice binds to one concrete task and room with a stable deterministic ordering.
- Unknown occupancy does not suppress a visit/access-check target. The housekeeper follows the existing knock, response, and work-key flow; unknown or silent occupancy never counts as permission or proof of vacancy. A room that is inaccessible, unreachable, stale or already claimed is not selected. Occupied-room cleaning proceeds only through existing explicit consent rules.
- Provider serialization omits engine-only candidate task IDs while the persisted frozen decision retains them for deterministic, replayable application.
- Two concurrent acceptances cannot both claim the same task or room; the losing choice gets an explainable recorded outcome and does not start work.
- A manager offer targets one eligible direct report and preserves recipient accept/decline, expiry and privacy.
- Timed work, guest consent, cancellation, causal evidence, saved-answer retry and restart/replay retain existing behavior.
- Packet rendering exposes the category before acceptance and concrete room only when the engine has selected it; provider output cannot choose an ineligible room.

Failure-first packet-scope tests were demonstrated against the old per-room behavior: 89 housekeeper choices and 53 manager offers failed the one-category-choice invariant. The combined focused backend suites (`world.test_rules`, `world.test_decision`, `world.test_services`, `world.test_engine`) pass 258 tests on MySQL. MySQL-backed service coverage exercises two accepted offers with one overlapping candidate in a single frozen boundary: stable serialized application yields one claimed task/activity and closes the later offer as unavailable. This proves the same-boundary claim guarantee; concurrent independent transactions are serialized by `_apply_boundary`'s run-row lock and task-row locks and are not a separate multi-process stress claim. Other cases cover exact task/offer expiry ties, transactional expiry rollback and recovery with bounded cooldowns and actor wakeups, unavailable acceptance, stale direct acceptance without an identical immediate refreeze, and the already-applied guard preventing a second claim/activity on replay. The no-refreeze behavior is intentional: the stale request is resolved once, and a new category choice requires a later engine boundary with fresh eligibility rather than repeating the same frozen choice. A pre-existing boundary-recovery fixture was aligned with the engine's fixed restaurant-table inventory. `makemigrations --check --dry-run`, `manage.py check`, `git diff --check`, frontend lint and production build pass. Ruff still reports six unrelated findings on changed files; each was confirmed on `origin/main` unchanged. Fresh independent exact-tree review passed. The separate test database and Compose project were used; Run 5's preserved database/run were not accessed and no provider calls were made. Do not access or resume Run 5's preserved DB/run or make provider calls as part of this code slice.

## Sequence decision

The 7a.3d gates A/B implementation and PR #115 correction are merged, but Run 5 stopped before provider calls at the guard's 53-option preflight. Therefore the Run 5 correctness proof needed before Gate C cannot currently reach a full day. Pull the already-committed 7b.1 JIT forward as a proof-enabling blocker fix, ahead of the next full-day run and before Gate C waiting implementation. This changes sequencing only; it does not mark 7a.3d complete or select table-wait policy. Update the roadmap in this PR and retain 7b.1's requirement to complete before calm-hotel acceptance.

## Acceptance and follow-on

Refresh the feature map and roadmap evidence with the Run 5 guard stop and this slice's exact implementation evidence. Mark the Run 5 full-day proof incomplete. Do not claim this fix completes calm-hotel acceptance. After the PR merges to `main`, create a fresh proof JIT from the merged head, confirm isolated run ownership and local inference lease, then run and monitor a new full-day proof with packet/outcome inspection and main-app recovery checks. Preserve the old Run 5 artifacts.

The Run 5 same-boundary offer/claim conflict, breakfast and dinner service capacity, seat-wait churn, and overnight sleep selection remain separate candidates for the fix list and roadmap. Reassess them against the full preserved evidence before the next 24-hour run; avoid interpreting counts as unique people unless explicitly deduplicated.
