# Operating standards certification

## Completed artifact custody

**Status: subscribed** to `agent-asset-marketplace@708377186f72af6d684666ec831e11f75ae38057`, `skills/completed-artifact-custody/references/standard.md`. The user explicitly authorized the focused cleanup-only PR documented here as a local workflow exception; this exception is not attributed to or used to change the immutable external standard.

### Repository route

The immutable subscription is recorded in [`operating-standards.json`](operating-standards.json). Root [`AGENTS.md`](../../AGENTS.md) routes contributors here and to the repository procedure in [plan custody](../plans/README.md) and [retire a completed planning artifact](../playbooks/collaboration/retire-completed-planning-artifact.md). When available, use the pinned standard's companion `completing-planning-artifacts` skill for task execution; the repository procedure remains the durable route in clones without that environment skill.

### Maintained practice

At the first substantive commit of each successor slice, inspect plans and other planning artifacts in that slice's scope against current `main`, merged code and PR state, their full stated scope, active work and inbound links. Classify each artifact semantically. A status, checkbox, age, filename or merged PR alone is not proof of completion.

Keep the artifact through the PR that completes its work. Retire it in the successor slice only when its full scope is delivered or explicitly abandoned, durable decisions and findings have been promoted to their canonical homes, and the successor base contains those outcomes. Update indexes and inbound links in the same focused change. Preserve active, future, mixed-scope and uncertain artifacts; when no successor slice exists, a completed artifact can remain tracked without being treated as current authority. The user explicitly authorized a focused cleanup-only successor PR for the then-current custody backlog. That was a specific local exception, not standing permission and not a change to the pinned standard.

For a plan that uses checkboxes, the completing owner updates implementation and applicable validation items in the same PR that delivers them, only when the work is done and supported by evidence. Preserve unresolved or conditional scope. Plan checkboxes do not track future exact-head review, hosted-check, or merge events; GitHub records those PR gates. Do not mark those events early or create a follow-up PR solely to close delivered work. The plan remains in the completing PR through merge, and eligible retirement remains a later successor-slice decision.

The live inventory route is `.agents/plans/README.md`; each plan is checked at use and at successor-slice start. The retirement playbook requires full-artifact reading, evidence review, promotion, link cleanup and exact-diff validation. Root contributor guidance points to the subscription and certification record. Root `AGENTS.md`, the owner PR playbook and worker/manager routes direct reviewers to root `REVIEW.md` and the active plan. There is no checker or marker convention that substitutes for this review.

The completing-slice and successor-slice checks are distinct: the completing owner promotes durable content and retains the artifact through merge; the successor owner refreshes main and confirms the artifact and promoted content are in that base before retiring it.

### First successor-slice evidence

At this successor slice's first commit, `ci-pr-metadata-edit-reruns.md` was classified against current main and merged PR #280. The controlled title edit produced metadata-specific skipped jobs with no steps; the required `Django tests` and `Frontend checks` remained green on the unchanged code head, and both passed on the later merge-base update before merge. The plan's separate branch-protection exception proposal was explicitly outside PR #280; the manager queue marks this plan's workflow work done and tracks the exception policy separately as active `ci-hosted-check-exception-policy`. The plan's own scope and its required split disposition were complete, its durable workflow behavior and test evidence remained in main and PR guidance, and the plan was retired in this successor slice. The separately scoped policy item remains active and was not retired.

The process also preserves `07a3c3-main-proof-rerun.md`, whose Run6 proof is explicitly incomplete, and `07e2-per-run-provider-permissions.md`, whose work is explicitly future and sequenced behind Stage 7 closeout. Those classifications use their own scope and current source/roadmap evidence, not status labels. Other retained artifacts are not used here as certification examples unless their own remaining scope or custody is evidenced.

### Drift control

Every agent changing any surface that implements or routes this standard maintains this certification and updates it when the route, practice or evidence changes. This includes, but is not limited to, the subscription/certification, root `AGENTS.md` and `REVIEW.md`, `.agents/README.md`, `.agents/plans/`, the retirement playbook, the owner PR completion playbook, and the manager/worker successor-slice entrypoints. The owner PR review verifies those routes and certification evidence. The subscription's full commit pin and definition path are machine-readable; updates require an explicit pin change and renewed review against that immutable source. The semantic inventory at the start of each successor slice is the operational check; no automated checker is required by this standard.

Mechanical evidence includes parsing the registry JSON and validating changed Markdown paths and anchors. Judgment-based evidence includes whole-scope classification against refreshed source, merged PRs, dependencies, roadmap references and active work; the checker output cannot certify that decision.
