# Worktree-local environment and database lifecycle

Status: implementation-reviewed-awaiting-integration.

Goal: Make a Survival Simulator worktree self-contained for local development: the generic helper provisions its Python environment and a private ignored `.env`, starts and migrates a Compose database scoped to that worktree, assigns conflict-free local ports, and destroys only that worktree's Compose resources during helper-driven removal.

## Scope

- Add `tools/run.py` command-bus capabilities consumed by the marketplace worktree helper: `install-deps --apply`, `worktree-setup --apply`, and `worktree-remove --check/--apply --worktree-root <path>`.
- Add repo-owned setup/teardown and identity validation under `tools/`; do not copy `.env` or provider credentials from another checkout. Generate a fresh Django secret and DB passwords; keep provider keys blank.
- Pin the worktree venv to Python 3.12, install requirements there, and install frontend dependencies in `frontend/` without touching global Python.
- Use a unique validated Compose project, DB name and loopback DB port per canonical Git worktree; add unique Django/Vite ports to the generated environment and make Vite read its configured port.
- Ensure ambient process variables cannot override managed worktree settings for Compose or Django migrations; the generated loopback `DB_HOST` and resource identity are validated.
- If the initial database bind fails due to a port collision, inspect and remove only partial containers for this verified project without deleting its volume, allocate a different DB port and retry once.
- Reserve ports recorded by verified sibling worktree manifests and serialize allocation/reallocation through a repository-scoped OS lock. Refuse allocation when a sibling marker exists but is malformed or inconsistent, since its active ports cannot be safely inferred.
- Preserve case-sensitive path distinctions when generating resource identities; normalize path case only on Windows.
- `worktree-setup` creates the ignored environment and ownership marker, starts only that worktree's DB, waits for health, and applies migrations. An existing or invalid environment is preserved and causes a clear refusal.
- `worktree-remove --check` is read-only and reports the validated project/volume; `--apply` verifies the exact registered target and marker, then uses Compose project identity to stop containers and remove that project volume only. Missing/mismatched ownership refuses cleanup.
- Update `.env.example`, `.gitignore` only if needed, `compose.yaml`, Vite config, README and local operations documentation.
- Add behavior tests for configuration generation, secret non-copying, port/project isolation, ownership mismatch, idempotence, cleanup refusal and CLI dispatch. Use Docker fakes for unit tests and one disposable real Compose lifecycle for acceptance; never touch existing projects.

## Execution

1. [x] Commit this plan before implementation.
2. [x] Implement the command bus and tested environment lifecycle. Prove no-overwrite and ambient-override tests fail when the relevant guard is deliberately removed, restore, and rerun focused tests; cover ownership refusals directly.
3. [x] Run focused tests, then perform real new worktree creation(s) with unique temporary branches, confirm the venv, generated config, healthy isolated DB and current schema, and remove them through the updated bundled helper. Verify their containers and volumes are gone and existing Compose projects are unchanged.
4. [x] Obtain fresh independent review of the exact Survival Simulator diff and the Marketplace hook contract; revise and repeat the relevant review/tests. Fresh reviews passed at Survival `ca05e527` and Marketplace `8ed8587`; Marketplace PR #353 merged at `7083771`.
5. [ ] Prepare a focused PR to `main`. Merge only after fresh independent review and required checks pass.

## Safety boundaries

No existing `.env`, database, volume, container, run, or provider credential is copied or removed. Compose project names are deterministic from the exact worktree identity and are checked against the marker before teardown. Final worktree cleanup uses only `docker compose down --volumes --remove-orphans` for that verified project; port recovery removes only its partial containers without deleting the volume. Never use broad Docker pruning. On setup/cleanup failure, retain the worktree and evidence for recovery rather than guessing.
