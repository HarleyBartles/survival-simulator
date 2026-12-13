---
name: local-simulation-operations
description: Use when starting, restarting, or debugging the local v2 app; applying Django model or database migrations; creating, selecting, or inspecting a run; diagnosing API schema drift; or clearing disposable runs after an incompatible schema or ruleset change.
---

# Local simulation operations

Read [the local schema and run lifecycle](../../runbooks/local-simulation-schema-and-runs.md) before operating the local app or changing its migration/reset workflow. The API migration guard, health response and `clear_simulation_runs` command are the standard mechanisms; do not invent ad hoc database cleanup or compatibility fixes for disposable prototype runs.

For linked-worktree environment creation and cleanup, follow the [worktree-local environment plan](../../plans/worktree-local-environment.md) and its `tools/run.py` command bus. Cleanup is scoped to an ownership-verified Compose project and must not use broad Docker pruning.
