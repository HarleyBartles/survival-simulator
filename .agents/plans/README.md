# Agent plans

Main's delivery roadmap is [`../roadmaps/version-two/roadmap.md`](../roadmaps/version-two/roadmap.md); the long-lived v3 branch has its replacement sequence in [`../roadmaps/version-three/roadmap.md`](../roadmaps/version-three/roadmap.md). All plan files live directly in this directory; do not create plan subfolders. Plans are bounded just-in-time specifications, not parallel roadmaps or a second status system. For substantive implementation, prefer one capability-sized plan naming observable behavior, domain and coordinator ownership, interfaces, dependencies, failure/recovery acceptance and stop conditions. Use the available `writing-plans` skill while preparing it. Include helper moves as tasks inside the capability plan; do not create a new tracked plan for each small extraction or handoff. A smaller standalone plan is appropriate for a genuine independent defect or a narrow decision with its own acceptance boundary.

Keep temporary source maps, commit/head receipts, review progress and test transcripts in the owner card or external scratch. Keep durable implementation intent and unresolved future scope in this directory. JIT-to-JIT links do not preserve an obsolete plan: when a successor slice begins, verify full scope and promotion against refreshed main, retire completed artifacts under the custody steps below, and remove or retarget inbound links in the same change.

The repository subscribes to [Completed Artifact Custody](../contracts/standards-certification.md#completed-artifact-custody), pinned in [`../contracts/operating-standards.json`](../contracts/operating-standards.json). At the first substantive commit of each successor slice, classify in-scope artifacts from their full scope and current repository evidence. Keep a plan through its completing PR; retire it in the successor slice only after full delivery or explicit abandonment, promotion of durable value, confirmation that the successor base contains that value, and updates to indexes and inbound links. Until a successor slice starts, a completed artifact may remain tracked without live authority.

For environment setup, tests, local API/Run/provider work and cleanup, follow the canonical [owner-isolated resource policy](../docs/collaboration/owner-isolated-resources-and-cleanup.md). Older plans may retain historical session-resource reservation wording; it is superseded and does not create a live reservation, approval requirement, or blocker. A plan's explicit scope exclusions still apply. Only the manager-coordinated single-run exception for evidenced shared-resource pressure or required measurement isolation can schedule otherwise independent sessions.

Keep a plan here while its work is active, future, mixed-scope, or explicitly uncertain. Before execution, refresh it against the current source and assignment, and obtain the required review.

Do not infer a plan status from its age or presence in this directory. Verify its delivery and remaining scope against the current master roadmap, merged code and PR state before using or retiring it.

Use the [retirement playbook](../playbooks/collaboration/retire-completed-planning-artifact.md) for both work points:

### Completing slice

1. Verify the outcome against the implementation, tests, and accepted decision record in the completing PR.
2. When a plan uses checkboxes, update its implementation and applicable validation items in the completing PR to reflect only work already done and supported by evidence. Keep unresolved or conditional scope open and explicit; do not imply that a broader plan is complete when the PR delivers only part of it.
3. Do not use plan checkboxes for future PR lifecycle events such as final exact-head review, hosted checks, or merge. Those remain PR gates recorded in GitHub; never check them off before they happen, and do not create a follow-up PR solely to record them or close delivered work.
4. Promote durable product or architecture decisions to `docs/` or an accepted ADR; promote reusable research and measurement findings to `.agents/research/`; update the single master roadmap only when its sequence, dependency, or future-work disposition changed.
5. Keep the plan tracked through the completing PR and confirm that the merged base contains the plan and promoted durable content. Do not remove it from the completing branch, including when the PR is squash-merged. Eligible retirement remains a later successor-slice decision under the custody steps below.

### Successor slice

At the first substantive commit of the next slice, refresh from current `main` and classify the plan's full scope. Retire it only after confirming that both the plan and its promoted durable content are present in that successor base and the plan is fully delivered or explicitly abandoned. Remove it and update indexes and inbound links in that first substantive commit. If either item is missing or uncertain, preserve the plan and resolve the gap first. If no successor slice starts, a completed plan may remain tracked without live authority. Git history preserves provenance; do not create duplicate archives.

Plan consolidation may be included in a substantive PR or delivered in a cleanup-only PR. A cleanup-only PR follows the same successor-slice custody rules: classify the full plan inventory against exact current main, verify canonical promotions are already merged, preserve active, future, mixed and uncertain work, and update indexes and inbound links. Use the normal independent review and hosted-check gates. Cleanup-only scope does not waive any custody condition.

Keep plans with remaining, conditional, mixed, or unresolved work until each part has a clear disposition. Do not retire a plan merely because one PR shipped if its stated scope is broader or it still carries an active dependency.

The local MCP Run inspection capability is delivered. Its durable behavior contract and setup instructions live in [`../specs/v3-local-mcp-run-inspection.md`](../specs/v3-local-mcp-run-inspection.md) and [`../runbooks/local-mcp-run-inspection.md`](../runbooks/local-mcp-run-inspection.md); its completed implementation plan has been retired after promotion. It is separate from v2 replacement and does not gate first-hotel acceptance or cutover.
