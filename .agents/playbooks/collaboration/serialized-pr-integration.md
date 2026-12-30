# Serialized PR integration

## Use when

The manager is admitting a standalone worker PR or a reviewed batch into the manager-owned accumulation PR and cutting a verified checkpoint to `main`.

## Compose

- Manager procedure: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Canonical policy: [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md), [shared records and dashboard](../../docs/collaboration/shared-records-and-dashboard.md).
- Live truth: GitHub PR, exact source head/base, fresh review, required check runs, merge queue/ruleset, main refs, affected owner goals/cards and resource custody.

## Steps

1. Refresh `origin/main` and read the live target. For a standalone PR, verify it targets `main` and its base/head match current refs. For a rolling batch, verify the accumulation PR head/base, owner commit chain and exact owner base; inspect the intervening source delta, owner review, local validation and stated dependency. Review descriptions for accurate scope claims, but do not require them to repeat head hashes or hosted run IDs; GitHub associates those with the PR.
2. Before independently reviewing, read root [`REVIEW.md`](../../../REVIEW.md) and the active plan, then verify fresh exact-head review PASS and applicable local validation for the selected integration. For a rolling batch, preserve prior owner evidence across a disjoint delta and request fresh evidence only where the delta changes behavior, contract, ownership, test meaning or acceptance. Require all four hosted contexts (`Django tests`, `Frontend checks`, `Vitest`, and `Tools pytest`) PASS on the final combined head for a main cut. Keep an accumulation PR draft until the combined exact-head review and all four required checks are green; the manager then performs the one-way ready transition before merge. If hosted status is unavailable, Expected, or failing, proceed only if the canonical [exceptional hosted-check waiver policy](../../docs/collaboration/pr-testing-and-integration.md#exceptional-hosted-check-waiver) applies and its evidence is verified. A metadata-only run may show skipped jobs while retaining the required static context names; verify the job conditions and same-head full green run rather than treating a stale Expected aggregation status as a new test result. Verify merge-group requirements if the repository currently uses a merge queue. Manager approval never waives required local evidence or independent review.
3. Check PR scope and changed files against concurrent work. File overlap affects order but does not invalidate a green PR. Choose one PR for serialized admission; do not merge concurrently.
4. Use the authorized GitHub merge/queue operation. Verify the resulting PR state and merge SHA.
5. Fetch `origin/main`, fast-forward the dedicated main checkout, and reconcile only affected roadmap/feature-map/resource and shared operational records.
6. Verify dashboard source revision and current owner assignments after the merge. Notify owners whose branches or contracts need refresh, using fresh thread routing.

## Stop condition

Do not merge if exact-head review evidence or applicable local test evidence is absent, or if an actual test or repository-owned workflow/setup failure remains. The manager may authorize only the documented external infrastructure outage or exact-head green-run/status-aggregation exception. For the aggregation exception, verify an unchanged head and completed full green hosted run on that exact SHA. Record the manager decision and evidence in the manager-owned handoff/coordination record. If criteria are not met, route the exact failure to the owner for repair and resume only after a fresh green handoff.
