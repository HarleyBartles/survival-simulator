# Repository contributor entrypoint

Before changing simulation behavior, option generation, state, time, persistence, replay or model evaluation:

1. Read [V2 simulation invariants](docs/v2/simulation-invariants.md). These are the product and model properties every slice must preserve.
2. Read the relevant row in the [feature map](docs/v2/feature-map.md) and the current [v2 roadmap](docs/v2/roadmap.md). Update the feature map when code or evidence changes a disposition.
3. Write or refresh a just-in-time implementation plan against the branch being changed. Do not treat later roadmap stages as approved executable plans.
4. Apply the [simulation-modeling skill](.agents/skills/simulation-modeling/SKILL.md) for modeling and behavior changes, and the [ADR workflow](.agents/skills/adr-workflow/SKILL.md) for durable architecture decisions.
5. Keep causal explanations visible from a person's observed situation and pressures, through eligible options and choice, to mechanical outcome.

The active integration target is `codex/version-2-simpy`. Feature work should use a short-lived branch and a pull request into that branch. Merge only after a fresh, independent review is green and required checks are green; then fast-forward the v2 checkout before the next roadmap slice.
