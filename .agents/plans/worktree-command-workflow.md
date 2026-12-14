# Worktree command workflow

Status: implementation underway after independent exact-plan review PASS.

## Goal

Make a new Survival Simulator linked worktree ready for Django and frontend work with one setup command, then ensure Django commands consistently use that worktree's dependencies and generated private environment. Preserve the current ownership-checked, project-scoped MySQL lifecycle and keep the repository command bus optional for generic Marketplace worktree creation.

## Scope

- Add `worktree-bootstrap --apply`, which installs this checkout's Python and frontend dependencies, then provisions its generated `.env`, private Django/database secrets, unique loopback ports, exact Compose database and migrations.
- Add `worktree-python <args...>`, which requires a registered worktree with a valid ready marker, invokes that worktree's `.venv` Python from the repository root, and supplies only the verified generated environment (with managed values overriding ambient values). This supports `manage.py runserver` and `manage.py test` without selecting global Python or forgetting the secret.
- Preserve existing `install-deps`, `worktree-setup`, and exact-target `worktree-remove --check/--apply` commands for existing callers and recovery.
- Update linked-worktree README and local operations guidance with the one-command setup, Django runner, and project-specific teardown.
- Add behavior tests for bootstrap ordering, generated environment use, global Python bypass prevention, incomplete/foreign marker refusal, and exact cleanup dispatch. Prove the runner test fails when the venv/environment selection guard is bypassed, then restore it.

## Boundaries

- No simulation behavior, schema, run, provider, shared database, or existing worktree resource changes.
- Do not auto-clean a failed or partial project outside the existing ownership-verified recovery path.
- Do not copy secrets or provider credentials from the root checkout or another worktree.
- Keep the Marketplace hook contract optional and generic: the repository supplies a no-argument `worktree-setup --apply` capability. Marketplace changes are out of this slice unless inspection proves its generic creation helper skips the repository setup hook or makes a repository-specific assumption.

## Evidence and integration

- Review the exact JIT before source edits.
- Run focused helper behavior tests, including the intentional failure proof, plus relevant static checks.
- Perform one disposable real linked-worktree bootstrap and confirm private `.env`, Python 3.12 dependency availability, isolated healthy schema-current database, runner-selected interpreter/environment, and exact helper teardown. Preserve unrelated owner resources.
- Obtain fresh independent exact-head review and open a draft PR only when the single integration slot is available. Merge only after review and configured checks pass, then fast-forward main and reconcile the dashboard.

## Acceptance question

Can an owner create a linked worktree, run one bootstrap command, then start/test Django through one command-bus wrapper without hitting missing dependency or secret-key setup errors or accidentally using global Python, while cleanup still removes only the verified worktree project?
