# Worktree-local environment and database lifecycle

Status: implementation-in-progress.

Goal: Make a Survival Simulator worktree self-contained for local development: the generic helper provisions its Python environment and a private ignored `.env`, starts and migrates a Compose database scoped to that worktree, assigns conflict-free local ports, and destroys only that worktree's Compose resources during helper-driven removal.

## Scope

- Add `tools/run.py` command-bus capabilities consumed by the marketplace worktree helper: `install-deps --apply`, `worktree-setup --apply`, and `worktree-remove --check/--apply --worktree-root <path>`.
- Add repo-owned setup/teardown and identity validation under `tools/`; do not copy `.env` or provider credentials from another checkout. Generate a fresh Django secret and DB passwords; keep provider keys blank.
- Pin the worktree venv to Python 3.12, install requirements there, and install frontend dependencies in `frontend/` without touching global Python.
- Use a unique validated Compose project, DB name and loopback DB port per canonical Git worktree; add unique Django/Vite ports to the generated environment and make Vite read its configured port.
- `worktree-setup` creates the ignored environment and ownership marker, starts only that worktree's DB, waits for health, and applies migrations. An existing or invalid environment is preserved and causes a clear refusal.
- `worktree-remove --check` is read-only and reports the validated project/volume; `--apply` verifies the exact registered target and marker, then uses Compose project identity to stop containers and remove that project volume only. Missing/mismatched ownership refuses cleanup.
- Update `.env.example`, `.gitignore` only if needed, `compose.yaml`, Vite config, README and local operations documentation.
- Add behavior tests for configuration generation, secret non-copying, port/project isolation, ownership mismatch, idempotence, cleanup refusal and CLI dispatch. Use Docker fakes for unit tests and one disposable real Compose lifecycle for acceptance; never touch existing projects.

## Execution

1. [ ] Commit this plan before implementation.
2. [ ] Implement the command bus and tested environment lifecycle. Prove negative ownership and no-overwrite tests fail when the relevant guard is deliberately removed, restore, and rerun focused tests.
3. [ ] Run focused tests, then perform one real new worktree creation with a unique temporary branch, confirm its venv, generated config, healthy isolated DB and current schema, and remove it through the updated bundled helper. Verify its container and volume are gone and existing Compose projects are unchanged.
4. [ ] Independently review the exact Survival Simulator diff and the marketplace hook contract; revise and repeat the relevant review/tests.
5. [ ] Commit through normal repository hooks and prepare a focused Draft PR to `main`. Merge only after fresh independent review and required checks pass.

## Safety boundaries

No existing `.env`, database, volume, container, run, or provider credential is copied or removed. Compose project names are deterministic from the exact worktree identity and are checked against the marker before teardown. Cleanup uses only `docker compose down --volumes --remove-orphans` for that verified project; never use broad Docker pruning. On setup/cleanup failure, retain the worktree and evidence for recovery rather than guessing.
