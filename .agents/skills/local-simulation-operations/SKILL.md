---
name: local-simulation-operations
description: Use when starting, restarting, or debugging the local v2 app; applying Django model or database migrations; creating, selecting, or inspecting a run; diagnosing API schema drift; or clearing disposable runs after an incompatible schema or ruleset change.
---

# Local simulation operations

Read [the local schema and run lifecycle](../../runbooks/local-simulation-schema-and-runs.md) before operating the local app or changing its migration/reset workflow. The API migration guard, health response and `clear_simulation_runs` command are the standard mechanisms; do not invent ad hoc database cleanup or compatibility fixes for disposable prototype runs.

For linked-worktree development, run `python tools/run.py worktree-bootstrap --apply` to install dependencies and prepare the private environment/database in order. Run Django commands through `python tools/run.py worktree-python -- ...` so they use that worktree's Python and generated `.env`. For cleanup, follow the [worktree-local environment plan](../../plans/worktree-local-environment.md) and use its `worktree-remove --check/--apply` command bus. Cleanup is scoped to an ownership-verified Compose project and must not use broad Docker pruning.

One worktree-scoped database can support multiple sequential, independent run records. Prefer that arrangement for sequential comparisons when all state under study is scoped to each run and the reviewed plan does not require parallel execution, a different source/configuration pin, or database-level isolation. Create a fresh run for each arm; do not continue a prior arm's run. Allocate separate worktrees/databases only for a concrete isolation or concurrency requirement, and record that requirement in the JIT plan.

Keep every retained API, database project and run tied to a current owner, checkpoint and finite release trigger. "For future reference" alone is not a sufficient reason to preserve disposable run infrastructure. After evidence handoff, confirm no process or request is active and remove only the exact verified worktree project through the named helper.
