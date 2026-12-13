# JIT: Recover incomplete worktree MySQL setup

**Base:** `main@503bba1f9df1225eeb55646965c956f17b2f8f41`.
**Branch:** `codex/worktree-local-mysql-recovery`.
**Parent design:** [Worktree-local environment and database lifecycle](worktree-local-environment.md).

## Goal

Keep a managed disposable worktree database startable on Docker Desktop hosts where InnoDB native asynchronous I/O fails with `io_setup() failed with EAGAIN`. If the first managed setup does not reach ready state, make retry deterministic without silently reusing a partially initialized database or touching another project's resources.

## Scope

- Keep ordinary/manual Compose behavior unchanged by default (`MYSQL_INNODB_USE_NATIVE_AIO=ON`). Generated worktree `.env` sets the value to `OFF` for the small disposable local database, and `compose.yaml` must pass the resolved value to `mysqld` as `--innodb-use-native-aio=...`; an env entry alone is inert. Check the rendered Compose command and effective MySQL setting for managed `OFF` and default `ON` configurations.
- Add an ownership-marker state transition from `starting` to `ready`. Legacy valid markers with no state remain supported and become ready after a successful setup.
- If setup fails before ready, retry may remove only the exact marker-verified Compose project, including its volume, and must verify project containers and volumes are gone. A ready project is never auto-deleted on setup failure.
- Keep the existing database-port collision retry behavior: remove only that project's partial containers, preserve its volume and retry with a new reserved port.
- Recognize Docker Desktop's Windows bind error (`Only one usage of each socket address`) as a port collision alongside the existing Docker/Linux wording, and cover the exact observed error in a unit test.
- Add falsifiable tests for generated config, failed first setup cleanup, stale `starting` recovery, ready database preservation and ambient environment isolation.
- Do not address Docker address-pool exhaustion, change global Docker settings, prune networks, or inspect/clean another session's project. That is a separate networking failure mode.

## Verification

- Run focused `pytest tools/test_worktree_environment.py` and perform behavior-breaking mutations for the incomplete-state cleanup and ready-volume preservation tests.
- Exercise one new isolated managed worktree end-to-end through setup, health, migration and helper-owned removal. Confirm marker identity, loopback ports, current schema, and absence of its containers/volumes afterward; verify existing projects remain unchanged.
- On a separate ready managed DB, force a published-port collision during setup. Verify the helper selects a new port and restarts the same project without removing its volume; write a sentinel row before retry and confirm it remains afterward.
- Run `git diff --check` and inspect the exact base-to-head diff. Request a fresh independent read-only subagent review before PR; resolve findings and re-review the final head. Do not run the full gate locally.

## Exit

The helper safely recovers an incomplete owned project, preserves ready databases on failure, and a new isolated worktree reaches current schema and can be removed without affecting existing projects. The PR is based on current `main`; this does not close Stage 2 simulation behavior or solve subnet-pool exhaustion.
