# Agent documentation

`.agents/` contains instructions and working records for people and agents changing this repository. It is not the source of product behavior or accepted architecture.

- [`skills/`](skills) defines recurring role and task procedures. A skill is the procedure source for its scope; other agent docs link to it instead of copying it.
- [`runbooks/`](runbooks) gives operational steps for bounded tasks such as local database and run lifecycle.
- [`roadmaps/version-two/`](roadmaps/version-two) is the operational v2 delivery sequence and implementation/evidence map. It records status and dependencies; it is not a product contract or executable plan.
- [`plans/`](plans) holds just-in-time implementation plans. Prefer one substantive plan per capability, with related helper and test steps inside it, instead of a chain of plans for each extraction. Use the available `writing-plans` skill when preparing a capability implementation plan. Keep source maps, transient head/test/review receipts and handoffs in owner cards or external scratch. A plan is executable only when the current assignment and exact-base review say so. Plans with active, future, mixed-scope, or uncertain work retain live authority here. Completed plans stay tracked through their completing PR, then are classified for retirement in the first substantive successor slice under the [plan custody policy](plans/README.md) and the certified [Completed Artifact Custody standard](contracts/standards-certification.md#completed-artifact-custody); without a successor slice they may remain tracked without authority.
- [`contracts/`](contracts) records immutable subscriptions to external operating standards and their repository certifications.
- [`research/`](research) holds audits, experiments and research evidence, with scope and limits stated in each record.
- [`coordination/`](coordination) documents shared operational record formats. Live cards, queue rows and resource custody live in the shared coordination directory, not here.

Accepted architecture decisions and durable product/domain contracts belong under [`docs/`](../docs/README.md). Simulation behavior is governed by [`docs/v2/simulation-invariants.md`](../docs/v2/simulation-invariants.md); current delivery disposition is in the agent roadmap and feature map.

There is one operational roadmap in this repository: [`roadmaps/version-two/roadmap.md`](roadmaps/version-two/roadmap.md). Stage-specific plans are not secondary roadmaps. Historical status is not current status: check current main, live PRs and owner goals before relying on an old plan or research snapshot. Promote durable decisions and findings before retiring completed artifacts; Git history preserves retired plans and provenance.
