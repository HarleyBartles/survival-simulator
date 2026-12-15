# Repository contributor entrypoint

For local app startup, Django tests, run selection, schema changes or disposable-run cleanup, read the [local simulation operations skill](.agents/skills/local-simulation-operations/SKILL.md) and its linked [schema and run lifecycle](.agents/runbooks/local-simulation-schema-and-runs.md). Apply migrations before using the UI; the API must report `schema: current`. Clear incompatible local runs only through the named command and only when authorized.

Before changing simulation behavior, option generation, state, time, persistence, replay or model evaluation:

1. Read [V2 simulation invariants](docs/v2/simulation-invariants.md). These are the product and model properties every slice must preserve.
2. Read the relevant row in the [feature map](docs/v2/feature-map.md) and the current [v2 roadmap](docs/v2/roadmap.md). Update the feature map when code or evidence changes a disposition.
3. Write or refresh a just-in-time implementation plan against the branch being changed. Do not treat later roadmap stages as approved executable plans.
4. Apply the [simulation-modeling skill](.agents/skills/simulation-modeling/SKILL.md) for modeling and behavior changes, and the [ADR workflow](.agents/skills/adr-workflow/SKILL.md) for durable architecture decisions.
5. Keep causal explanations visible from a person's observed situation and pressures, through eligible options and choice, to mechanical outcome.
6. For staff organization, follow [ADR-0010](docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0015](docs/decisions/0015-explicit-staff-reporting-and-role-work.md), and [ADR-0030](docs/decisions/0030-active-role-obligations-for-demand-backed-work.md): derive titles and departments from the typed job catalog, expose only the decision owner's role and direct supervisor, keep real demand-backed shift work visible without forcing work from job title alone, and keep reporting separate from access, trust, knowledge, task acceptance and coworkers' live state.

The active integration target is `main`. Feature work should use a short-lived branch and a pull request into `main`. Merge only after a fresh, independent review is green and required checks are green; then fast-forward the main checkout before the next roadmap slice.

For parallel work, each change owner dispatches a fresh, read-only subagent review of the exact final diff from their own session. Keep review, fixes and repeat review inside the same active goal until the independent review is green. Findings and a review in progress are normal work, not blockers that require another session or manager to review or fix the change.

For a live progress view, run `python tools/roadmap_dashboard.py --serve --port 8876` from the repository root and open `http://127.0.0.1:8876`. The dashboard reads the locally fetched `origin/main` roadmap, linked plans available in its own checkout, owner session cards, the resource ledger, and open design questions from the shared coordination directory. Run `git fetch origin main` to update the local main reference; the dashboard shows its exact revision. The displayed checkout and card timestamps identify the sources; verify live ownership before acting. Set `SURVIVAL_COORDINATION_ROOT` to use another shared directory. Follow the [coordination guide](.agents/coordination/README.md).

For parallel work, follow the [collaboration goal loop](.agents/skills/collaboration-goal-loop/SKILL.md). A session assignment is not an active Codex goal until its owner creates it with the goal tool in that session's thread; the owner card mirrors the goal but does not replace it.

Older files under `.agents/specs/` and `.agents/plans/` are retained v1 design and execution history unless a v2 roadmap row or JIT plan links to them explicitly. They can inform a v2 design, but their snapshot numbers, code paths, completion states and `main` merge instructions do not govern v2. The authoritative v2 sequence is `docs/v2/roadmap.md`, with behavior constraints in `docs/v2/simulation-invariants.md` and current disposition in `docs/v2/feature-map.md`.
