# Serialized PR integration

## Use when

The manager is deciding whether a worker-owned PR can enter integration and merging it into `main`.

## Compose

- Manager procedure: [manager-loop skill](../../skills/manager-loop/SKILL.md).
- Canonical policy: [PR testing and integration](../../docs/collaboration/pr-testing-and-integration.md), [shared records and dashboard](../../docs/collaboration/shared-records-and-dashboard.md).
- Live truth: GitHub PR, exact source head/base, fresh review, required check runs, merge queue/ruleset, main refs, affected owner goals/cards and resource custody.

## Steps

1. Refresh `origin/main` and read the live PR. Verify it targets `main` and that the reported base/head match current refs and PR body.
2. Independently verify fresh exact-head review PASS and both hosted checks PASS on that same head. Confirm no pending, skipped, failing, or newer run supersedes the evidence. Verify merge-group requirements if the repository currently uses a merge queue. If and only if the canonical [exceptional hosted-check waiver policy](../../docs/collaboration/pr-testing-and-integration.md#exceptional-hosted-check-waiver) applies, follow its evidence and approval steps; manager approval does not waive local tests or independent review.
3. Check PR scope and changed files against concurrent work. File overlap affects order but does not invalidate a green PR. Choose one PR for serialized admission; do not merge concurrently.
4. Use the authorized GitHub merge/queue operation. Verify the resulting PR state and merge SHA.
5. Fetch `origin/main`, fast-forward the dedicated main checkout, and reconcile only affected roadmap/feature-map/resource and shared operational records.
6. Verify dashboard source revision and current owner assignments after the merge. Notify owners whose branches or contracts need refresh, using fresh thread routing.

## Stop condition

Do not merge if exact-head review evidence or applicable local test evidence is absent, or if a hosted failure is not conclusively external infrastructure. A documented manager waiver may cover only an eligible hosted infrastructure outage, never a product/test or repository-owned workflow failure. If the exception criteria are not met, route the exact failure to the owner for repair and resume only after a fresh green handoff.
